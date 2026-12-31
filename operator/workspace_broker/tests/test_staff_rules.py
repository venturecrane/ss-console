"""A standing rule one of the client's staff states in an email, and takes back, in their own words.

End to end on the real parts: the broker's verbs against a fake mailbox, the real root intake and the real applier
into a store on disk. Every person, matter and sentence is invented.
"""

from __future__ import annotations

import html
import json
import re
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
from operator_connector_sdk.library import roster as attorney_roster
from test_rule_retire_by_smd import seat  # noqa: F401 - pytest finds the imported fixture by name

from workspace_broker import (
    handover,
    handover_return,
    preference_purge,
    preference_record,
    rule_record_words,
    rule_said,
    rule_undo,
    seat_note,
    smd_owed,
)
from workspace_broker.html_canon import plain_html
from workspace_broker.rule_said import wording_rules_store
from workspace_broker.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

PARALEGAL, ATTORNEY, ADMIN = "pat@firm.example", "avery@firm.example", rb.ADMIN
ROBIN, SECOND = "robin@firm.example", "blake@firm.example"
SCANNER, OPERATOR = "scanner@firm.example", rb.MAILBOX
NAMED = "named_in_the_rule"
RULE = "Always open with the total of the medical bills."
UNDO = "Actually never mind, go back to how it was."
FIRM = rb.YAML.replace(
    "  admins:", f"  device_senders:\n    - address: {SCANNER}\n      replies_to: {ADMIN}\n  admins:"
)
ID2 = "<CAsecond-email@mail.firm.example>"


@pytest.fixture(autouse=True)
def roster(tmp_path, monkeypatch):
    people = tmp_path / "attorneys"
    people.mkdir()
    signing = [{"name": "Avery Quill", "emails": [ATTORNEY]}, {"name": "Blake Orr", "emails": [SECOND]}]
    (people / attorney_roster.FILE_NAME).write_text(json.dumps({"schema_version": 1, "attorneys": signing}))
    monkeypatch.setenv(attorney_roster.DIR_ENV, str(people))
    monkeypatch.setattr(handover, "switched_on", lambda: handover.REASONS)


class Desk:
    """One seat: emails arrive, the Operator Agent's verbs are called, the root intake runs."""

    def __init__(self, seat):
        self.broker, self.intake, self.vault = seat
        self.broker.customer_path.write_text(FIRM)
        self.box = rb.FakeMailbox()
        self.broker.msgraph._opener = self.box
        self.db = self.broker.audit_db_path
        self.ran: set[str] = set()

    def email(self, sender: str, *lines: str, imid: str = rb.IMID, quoted: str = "", **over) -> None:
        html = "<html><body>" + "".join(f"<p>{line}</p>" for line in lines) + "</body></html>"
        whole = html + (f"<blockquote>From: {sender}<br>{quoted}</blockquote>" if quoted else "")
        self.box.message.update(
            {
                "from": {"emailAddress": {"address": sender}},
                "internetMessageId": imid,
                "subject": "Letters",
                "uniqueBody": {"contentType": "html", "content": html},
                "body": {"contentType": "html", "content": whole},
                **over,
            }
        )
        self.sender = sender

    def _ask(self, **req) -> dict:
        return smd._agent(self.broker, **{"sender": self.sender, "message_id": rb.GRAPH_ID, **req})

    def state(self, text: str | list[str] = RULE, *kinds: str, whose: str = "everyone", **declared) -> dict:
        """What the overlay sends: the agent's own reading."""
        reach = {"about": "wording", "doc_kinds": list(kinds), "whose": whose, **declared}
        return self._ask(action="rule_record_stated", text=text, **reach)

    def undo(self, rule_id: str, quote: str = UNDO) -> dict:
        return self._ask(action="rule_stated_undo", rule_id=rule_id, quote=quote)

    def rules(self, sender: str) -> dict[str, str]:
        got = smd._agent(self.broker, action="rule_undo_list", sender=sender)
        return {r["id"]: r["whose"] for r in got["rules"]}

    def install(self) -> None:
        for run in sorted(self.broker.establishment.runs_dir.iterdir()):
            if run.is_dir() and run.name not in self.ran:  # the root intake takes each run once
                self.ran.add(run.name)
                self.intake.process_run(run)
        with self.broker._establish_lock:
            preference_purge.read_back(self.broker)

    def recorded(
        self, sender: str = PARALEGAL, text: str = RULE, *kinds: str, imid: str = rb.IMID, over=None, **more
    ) -> str:
        """``sender``'s rule, stated and installed."""
        self.email(sender, "Hi,", text, imid=imid, **(over or {}))
        out = self.state(text, *(kinds or ("demand_letter",)), **more)
        assert out["accepted"] is True, out
        self.install()
        assert out["proposal_id"] in self.store(), "the rule did not install"
        return out["proposal_id"]

    def store(self) -> dict[str, dict]:
        rules, why = rule_undo.rule_store_read.wording_rules(rule_undo.rule_store_read.spec_dir())
        assert rules is not None, why
        return {r["rule_id"]: r for r in rules}

    def hand(self, ref: str, *kinds: str, talk: str = "CONV-1") -> str:
        """The workspace's row for a request in thread ``talk``, one task a kind."""
        tasks = [
            {
                "id": f"t{i}",
                "lane": "drafting",
                "document_class": k,
                "matter_id": "",
                "matter_number": "900301",
                "envelope": {},
            }
            for i, k in enumerate(kinds)
        ]
        assert smd_owed.record(
            self.db, None, handover.KIND_JOB_REQUEST, ref, "a request", page=False, document_class=kinds[0],
            matter_number="900301", refusal_code="", envelope={"lane": "drafting", handover.TASKS: tasks},
        )  # fmt: skip
        conn = sqlite3.connect(self.db)
        with conn:
            conn.execute("UPDATE smd_owed SET conversation_id=? WHERE request_ref=?", (talk, ref))
            owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref=?", (ref,)).fetchone()[0]
        conn.close()
        return owed

    def deliver(self, owed: str, message: str = "Hi Pat,\n\nThe letter is filed.") -> dict:
        got = handover_return.deliver(self.db, None, owed, "answer", [], [], message=message)
        return {**got, "text": self.text(owed)}

    def text(self, owed: str) -> str:
        return (handover_return.HandedLedger(self.db).read(owed) or {}).get("text") or ""


@pytest.fixture
def desk(seat):
    return Desk(seat)


EVERYONE = f'Got it. From now on, for every demand letter, for everyone here: "{RULE[:-1]}". {rule_said.CORRECT_ME}'
DONE = f'Done. "{RULE[:-1]}" no longer applies.'


# -- stating a rule --------------------------------------------------------------------------------------------


def test_a_paralegals_rule_with_the_kind_named_applies_to_everyone(desk) -> None:
    desk.email(PARALEGAL, "Hi,", f"For demand letters: {RULE}")
    out = desk.state(["For demand letters:", RULE], "demand_letter")
    assert out["accepted"] is True and out["say"] == EVERYONE.replace("Always open", "For demand letters: Always open")
    desk.install()
    rule = desk.store()[out["proposal_id"]]
    assert (rule["doc_kinds"], rule["instructed_by"]) == (["demand_letter"], PARALEGAL) and not rule.get("attorney")
    assert smd._actors(desk.broker, RULE_RECORDED_BY_SMD_ACTION_TYPE) == [("stated-in-revision", "agent")]


def test_with_no_kind_named_the_threads_one_demand_letter_supplies_it(desk) -> None:
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter")
    desk.email(PARALEGAL, "Thanks.", RULE)
    out = desk.state(RULE)
    assert out["accepted"] is True and out["say"] == EVERYONE, out


EVERY = wording_rules_store.KINDS


@pytest.mark.parametrize(
    ("rule", "kinds", "for_"),
    [
        ("From now on, spell out dates everywhere.", EVERY, "for every document"),
        ("Pleadings charts should be landscape.", ("pleadings_chart",), "for every pleadings chart"),
        ("For depo prep, put exhibits first.", ("depo_outline",), "for every deposition outline"),
    ],
)
def test_the_kinds_the_agent_read_stand_whatever_the_emails_words(desk, rule: str, kinds, for_: str) -> None:
    """Work in the thread changes nothing. FALSIFIER: a fixed list of words decided which kinds an email named."""
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter")
    desk.email(PARALEGAL, "Thanks.", rule)
    out = desk.state(rule, *kinds)
    assert out["accepted"] is True and f"{for_}, for everyone here" in out["say"], out
    desk.install()
    assert set(desk.store()[out["proposal_id"]]["doc_kinds"]) == set(kinds)


@pytest.mark.parametrize("other", ["mediation_brief", "gadget_list", ""])
def test_any_other_work_in_the_thread_means_no_single_kind(desk, other: str) -> None:
    """A second piece of work counts whatever it is: a kind with no rules of its own, and one nobody named."""
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter")
    desk.hand("<CAsecond@mail.firm.example>", other)
    desk.email(PARALEGAL, RULE)
    assert desk.state(RULE)["to_smd"] is True
    smd._nothing_written(desk.broker)


def test_a_kind_the_rules_are_not_kept_for_goes_to_smd(desk) -> None:
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter")
    desk.email(PARALEGAL, RULE)
    for declared in (("sonnet",), ("memo", "sonnet")):
        assert desk.state(RULE, *declared)["to_smd"] is True


def test_in_a_thread_with_two_kinds_it_goes_to_smd(desk) -> None:
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter", "mediation_brief")
    desk.email(PARALEGAL, RULE)
    out = desk.state(RULE)
    assert (out["accepted"], out["to_smd"], out["technical"]) == (False, True, False)
    smd._nothing_written(desk.broker)


def test_another_threads_work_never_supplies_the_kind(desk) -> None:
    desk.hand("<CAother@mail.firm.example>", "demand_letter", talk="CONV-9")
    desk.email(PARALEGAL, RULE)
    assert desk.state(RULE)["to_smd"] is True


@pytest.mark.parametrize(
    "words",
    [
        "In my demand letters, always open with the total of the bills.",
        "Demand letters I sign open with the total of the bills.",
        "Open with the total of the bills in the demands with my name on them.",
        "Any demand going out under my signature leads with the bills.",
    ],
)
def test_an_attorneys_own_demand_letters_are_theirs_alone_by_the_rosters_name(desk, words: str) -> None:
    desk.email(ATTORNEY, words)
    out = desk.state(words, "demand_letter", whose="sender")
    assert out["say"].startswith(f'Got it. From now on, for your demand letters: "{words[:-1]}')
    desk.install()
    assert desk.store()[out["proposal_id"]]["attorney"] == "Avery Quill"


def test_everyones_rule_stays_everyones_in_an_email_that_also_says_my_demand_letters(desk) -> None:
    rule = "All our demand letters should open with the bills."
    desk.email(ATTORNEY, "Please fix my demand letters for the Vale matter.", rule)
    assert "for every demand letter, for everyone here" in desk.state(rule, "demand_letter")["say"]


@pytest.mark.parametrize(
    ("sender", "whose", "said"),
    [
        (ADMIN, "Avery Quill", "for Avery Quill's demand letters: "),  # an administrator, for an attorney
        (ADMIN, "avery  quill", "for Avery Quill's demand letters: "),
        (ATTORNEY, "Avery Quill", "for your demand letters: "),  # their own, by name
        (PARALEGAL, "sender", ""),  # not a signing attorney
        (PARALEGAL, "Avery Quill", ""),  # not an administrator
        (ATTORNEY, "Blake Orr", ""),
        (ADMIN, "Nobody Here", ""),  # not on the roster
        (ADMIN, "", ""),
        (ADMIN, None, ""),
    ],
)
def test_whose_is_only_what_the_sender_may_say(desk, sender: str, whose, said: str) -> None:
    desk.email(sender, RULE)
    out = desk.state(RULE, "demand_letter", whose=whose)
    if said:
        assert said in out["say"], out
    else:
        assert (out["accepted"], out["to_smd"]) == (False, True), out
        smd._nothing_written(desk.broker)


def test_a_rule_for_one_reader_is_kept_and_said_back(desk) -> None:
    rule = "In letters to adjusters, open with the claim number."
    desk.email(PARALEGAL, rule)
    out = desk.state(rule, "letter", reader="adjuster")
    assert "for every letter written to an adjuster, for everyone here: " in out["say"]
    desk.install()
    assert desk.store()[out["proposal_id"]]["reader"] == "adjuster"
    assert desk.state(rule, "letter", reader="the plumber")["to_smd"] is True


def test_an_administrators_rule_still_applies(desk) -> None:
    kept = desk.recorded(ADMIN)
    assert desk.store()[kept]["instructed_by"] == ADMIN


def test_the_same_words_from_a_second_person_are_one_rule(desk) -> None:
    first = desk.recorded(PARALEGAL)
    desk.email(ROBIN, RULE, imid=ID2)
    again = desk.state(RULE, "demand_letter")
    assert again["already_recorded"] is True and again["proposal_id"] == first and again["say"] == EVERYONE
    assert desk.rules(ROBIN) == {first: rule_undo.THEIRS}


def test_the_same_words_for_other_documents_are_another_rule(desk) -> None:
    """FALSIFIER: compare the words alone and the attorney hears the rule covers everyone, or nobody else."""
    everyones = desk.recorded(PARALEGAL)
    own = desk.recorded(ATTORNEY, whose="sender", imid=ID2)
    assert own != everyones and set(desk.store()) == {own, everyones}


@pytest.mark.parametrize("about", ["something_else", "", None, "voice"])
def test_a_rule_that_is_not_about_a_document_goes_to_smd(desk, about) -> None:
    """The agent read it; a kind of document in the sentence, or in the thread, changes nothing."""
    desk.hand("<CAfirst@mail.firm.example>", "demand_letter")
    words = "Have Robin look over each demand letter first."
    desk.email(PARALEGAL, words)
    out = desk.state(words, "demand_letter", about=about)
    assert out["accepted"] is False and out["to_smd"] is True, out
    smd._nothing_written(desk.broker)


def test_a_rule_about_layout_is_kept_as_layout(desk) -> None:
    kept = desk.recorded(PARALEGAL, "Number the pages of a demand letter at the foot.", about="layout")
    assert kept in desk.store()


@pytest.mark.parametrize(
    ("words", "kind"),
    [
        ("For every legal draft, save each statute it cites in a folder on the matter.", "named_in_the_rule"),
        ("Save a PDF beside the Word file of each demand letter.", "demand_letter"),
    ],
)
def test_a_rule_about_what_is_saved_with_a_document_is_kept(desk, words, kind) -> None:
    """FALSIFIER: it went to SMD, and the person was told it was not set up (2026-12-30)."""
    desk.email(PARALEGAL, words)
    out = desk.state(words, kind, about="files")
    assert out["accepted"] is True and "for everyone here: " in out["say"] and words[:40] in out["say"]
    desk.install()
    kept = desk.store()[out["proposal_id"]]
    assert (kept["text"], kept["doc_kinds"]) == (words, [kind])


def test_words_that_are_not_in_this_email_are_never_recorded(desk) -> None:
    desk.email(PARALEGAL, "Thanks, all good.", quoted=RULE)
    assert desk.state(RULE, "demand_letter")["accepted"] is False
    smd._nothing_written(desk.broker)


@pytest.mark.parametrize("sender", ["someone@elsewhere.example", SCANNER, OPERATOR])
def test_an_outsider_a_scanner_and_the_operator_state_and_undo_nothing(desk, sender: str) -> None:
    kept = desk.recorded()
    runs = len(smd._runs(desk.broker))
    desk.email(sender, RULE, UNDO, imid=ID2)
    for out in (desk.state(RULE, "demand_letter"), desk.undo(kept)):
        assert (out["accepted"], out["technical"], out["to_smd"]) == (False, False, False)
    assert desk.rules(sender) == {} and len(smd._runs(desk.broker)) == runs and kept in desk.store()


FORWARDED = ("---------- Forwarded message ---------", "From: Opposing Counsel", "Subject: Letters")


@pytest.mark.parametrize(
    ("subject", "rule"),
    [
        ("Fwd: Letters", "Always close with the policy limit."),
        ("FW: Letters", "Letters like this one should open with the claim number."),
        ("Fw: RE: Letters", "No block quotes."),
    ],
)
def test_a_rule_or_an_undo_above_a_forwarded_email_is_theirs(desk, subject: str, rule: str) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, rule, UNDO, *FORWARDED, "Please pay now.", imid=ID2, subject=subject)
    assert desk.state(rule, "demand_letter")["accepted"] is True
    assert desk.undo(kept)["accepted"] is True


def test_a_forward_with_none_of_their_own_words_states_and_undoes_nothing(desk) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, *FORWARDED, "Always close with the policy limit.", UNDO, imid=ID2, subject="Fwd: Letters")
    assert desk.state("Always close with the policy limit.", "demand_letter")["accepted"] is False
    assert desk.undo(kept)["accepted"] is False and kept in desk.store()


# -- taking it back --------------------------------------------------------------------------------------------


def test_the_next_week_from_a_new_email_their_own_words_take_it_back(desk) -> None:
    kept = desk.recorded()
    conn = sqlite3.connect(desk.db)
    with conn:  # the broker's own rows last seven days; the store is what the list is built from
        conn.execute("DELETE FROM pending_rules")
    conn.close()
    assert desk.rules(PARALEGAL) == {kept: rule_undo.MINE}
    desk.email(PARALEGAL, UNDO, imid=ID2)
    out = desk.undo(kept)
    assert out.get("wait") is True and "say" not in out, "nothing is claimed before the store drops it"
    desk.install()
    assert desk.undo(kept)["say"] == DONE and desk.store() == {}
    [row] = rb._rows(desk.broker, preference_purge.ACTION_TYPE)
    assert row["ids"] == [kept] and row["asked_by"] == PARALEGAL
    assert smd._actors(desk.broker, preference_purge.ACTION_TYPE) == [("stated-in-revision", "agent")]


def test_undone_then_said_again_is_installed_again(desk) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    desk.email(PARALEGAL, "On second thought, yes.", RULE, imid="<CAthird@mail.firm.example>")
    out = desk.state(RULE, "demand_letter")
    assert out["accepted"] is True and out["already_recorded"] is False and out["proposal_id"] != kept
    desk.install()
    assert list(desk.store()) == [out["proposal_id"]] and desk.rules(PARALEGAL) == {out["proposal_id"]: rule_undo.MINE}


def test_undone_twice_gets_the_same_answer_and_one_removal(desk) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    assert desk.undo(kept)["wait"] is True and desk.undo(kept)["wait"] is True
    desk.install()
    desk.email(PARALEGAL, "Did you undo that?", imid="<CAthird@mail.firm.example>")
    assert desk.rules(PARALEGAL) == {kept: rule_undo.GONE}
    assert desk.undo(kept, "undo that")["say"] == DONE
    assert len(rb._rows(desk.broker, preference_purge.ACTION_TYPE)) == 1


def test_someone_elses_rule_is_left_in_place_and_an_administrator_takes_it_back(desk) -> None:
    kept = desk.recorded()
    desk.email(ROBIN, UNDO, imid=ID2)
    assert desk.rules(ROBIN) == {kept: rule_undo.THEIRS}
    assert desk.undo(kept)["say"] == f'"{RULE[:-1]}" was set by someone else here, so I\'ve left it in place.'
    desk.install()
    assert kept in desk.store()
    desk.email(ADMIN, "Undo that.", imid="<CAthird@mail.firm.example>")
    assert desk.rules(ADMIN) == {kept: rule_undo.MINE}
    assert desk.undo(kept, "undo that")["wait"] is True
    desk.install()
    assert desk.undo(kept, "undo that")["say"] == DONE


def test_the_install_not_finished_when_the_undo_arrives(desk) -> None:
    """FALSIFIER: remove it before it is in the store and the late install brings it back."""
    desk.email(PARALEGAL, RULE)
    kept = desk.state(RULE, "demand_letter")["proposal_id"]
    desk.email(PARALEGAL, UNDO, imid=ID2)
    assert desk.undo(kept) == {"ok": True, "accepted": True, "wait": True}
    assert rb._rows(desk.broker, preference_purge.ACTION_TYPE) == [] and len(smd._runs(desk.broker)) == 1
    desk.install()
    assert desk.undo(kept)["wait"] is True
    desk.install()
    assert desk.undo(kept)["say"] == DONE and desk.store() == {}


@pytest.mark.parametrize(
    ("rule_id", "quote", "to_smd"),
    [
        ("", UNDO, True),
        ("0badc0de", UNDO, True),
        (None, "forget the bills rule", False),
        (None, " ... ", False),
        (None, "go back to ho", False),  # part of a word is not their words
        (None, "ever mind", False),
    ],
)
def test_a_rule_not_on_the_list_or_words_not_in_the_email_remove_nothing(desk, rule_id, quote: str, to_smd) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2, quoted="please forget the bills rule")
    out = desk.undo(kept if rule_id is None else rule_id, quote)
    assert (out["accepted"], out["to_smd"], out["technical"]) == (False, to_smd, False)
    desk.install()
    assert kept in desk.store()


def test_undoing_the_last_rule_leaves_a_store_the_next_rule_goes_into(desk) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    assert desk.store() == {}
    assert desk.recorded(PARALEGAL, "Close with the policy limit.", imid="<CAthird@mail.firm.example>") in desk.store()


@pytest.mark.parametrize("bad", ["not json", {"schema_version": 1, "classes": {}}])
def test_an_undo_over_a_store_that_cannot_be_read_removes_and_says_nothing(desk, bad) -> None:
    """FALSIFIER: read as empty, one undo installed an empty store and said Done."""
    from establish_intake.intake import spec_object_key

    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    desk.undo(kept)
    held = (bad if isinstance(bad, str) else json.dumps(bad)).encode()
    key = spec_object_key(desk.intake.slug)
    desk.vault.objects[key] = held
    desk.install()
    assert desk.vault.objects[key] == held and kept in desk.store()
    assert desk.undo(kept)["accepted"] is False


def test_undo_that_about_a_filed_document_removes_nothing(desk) -> None:
    """The Operator Agent names no rule for it: whatever it calls, no rule goes."""
    kept = desk.recorded()
    desk.email(PARALEGAL, "The letter you filed today went to the wrong matter, undo that.", imid=ID2)
    assert desk.undo("", "undo that")["accepted"] is False
    desk.install()
    assert kept in desk.store()


def test_a_removal_that_did_not_remove_is_a_failure_and_claims_nothing(desk) -> None:
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    desk.undo(kept)
    run = preference_purge.runs_of(desk.broker, kept)[0]["run_id"]
    (desk.broker.establishment.results_dir / f"{run}.json").write_text(json.dumps({"status": "rejected"}))
    out = desk.undo(kept)
    assert (out["accepted"], out["technical"]) == (False, True)
    assert rb._rows(desk.broker, preference_purge.ACTION_TYPE) == []
    owed = desk.hand(ID2, "demand_letter")
    assert "no longer applies" not in desk.deliver(owed)["text"]


def test_a_rule_smd_recorded_by_hand_is_not_offered(desk) -> None:
    desk.email(ADMIN, RULE)
    subject = {"output_class": "work_product", "property": "voice", "doc_kinds": ["demand_letter"]}
    assert smd._record(desk.broker, text=RULE, subject=subject)["accepted"] is True
    desk.install()
    assert len(desk.store()) == 1 and desk.rules(ADMIN) == {}


# -- one sentence, one reply ------------------------------------------------------------------------------------


def test_a_rule_and_a_request_in_one_email_the_sentence_is_on_the_one_reply_once(desk) -> None:
    desk.recorded()
    owed = desk.hand(rb.IMID, "demand_letter")
    text = desk.deliver(owed)["text"]
    assert text == f"Hi Pat,\n\nThe letter is filed.\n\n{EVERYONE}"
    assert desk.deliver(owed)["code"] == "already_delivered" and desk.text(owed) == text
    later = desk.hand("<CAlater@mail.firm.example>", "demand_letter")
    assert "From now on" not in desk.deliver(later)["text"]


def test_a_rule_not_yet_in_force_is_not_on_the_reply(desk) -> None:
    desk.email(PARALEGAL, RULE)
    desk.state(RULE, "demand_letter")
    owed = desk.hand(rb.IMID, "demand_letter")
    assert "From now on" not in desk.deliver(owed)["text"]


def test_a_sentence_the_operators_own_reply_carried_is_not_said_again(desk) -> None:
    desk.recorded()
    payload = {"message_id": rb.GRAPH_ID, "comment": f"Hi Pat,\n\n{EVERYONE}\n\nThanks,"}
    desk.box.post_status = 400  # the reply failed to go: nothing was said
    with pytest.raises(Exception, match="400"):
        _reply(desk, payload)
    assert _unsaid(desk) == 1
    desk.box.post_status = None
    _reply(desk, payload)
    assert _unsaid(desk) == 0
    assert "From now on" not in desk.deliver(desk.hand(rb.IMID, "demand_letter"))["text"]


def _unsaid(desk) -> int:
    conn = sqlite3.connect(desk.db)
    try:
        return conn.execute("SELECT COUNT(*) FROM rule_said WHERE said_at IS NULL").fetchone()[0]
    finally:
        conn.close()


def _reply(desk, payload: dict) -> dict:
    anchor = {"kind": "graph_message", "graph_message_id": rb.GRAPH_ID}
    req = {"action": "msgraph_reply", "payload": payload, "session_id": "s-1", "anchor": anchor}
    return desk.broker.handle(req, peer_pid=rb.GATEWAY_PID, peer_uid=rb.AGENT_UID)


@pytest.fixture
def quiet(desk, monkeypatch):
    """The workspace ends a request as one our own message already answered."""
    monkeypatch.setattr(handover_return.handover_settle, "quiet_ok", lambda *a: None)
    return lambda owed: handover_return.deliver(desk.db, None, owed, handover_return.handover_settle.QUIET, [], [])


def _turn_open(desk) -> None:
    seat_note._change(desk.db, rb.IMID, lambda env, _r, _c: env.update({seat_note.OPEN_KEY: {rb.IMID: _now()}}) or True, switch=False)  # fmt: skip


def test_a_quiet_ending_still_says_the_one_sentence(desk, quiet) -> None:
    desk.recorded()
    owed = desk.hand(rb.IMID, "demand_letter")
    seat_note.keep(desk.db, rb.IMID, f"Hi Pat,\n\n{EVERYONE}\n\nThanks,")
    note = json.loads(_row(desk, owed)["envelope_json"])[seat_note.KEY][0]["text"]
    assert EVERYONE not in note and rule_said.IN_NOTE in note
    assert quiet(owed)["reply_owed"] is True
    sent = desk.broker.handle(
        {"action": "task_note_send", "kind": "handover_job", "job_id": owed}, peer_pid=1, peer_uid=0
    )
    assert sent["outcome"] == "sent", sent
    assert plain_html(EVERYONE) in desk.box.bodies[-1]["message"]["body"]["content"] and len(desk.box.replies()) == 1
    assert "reply_owed" not in quiet(owed)


def test_a_quiet_ending_waits_while_the_operators_turn_is_open_whatever_it_has_said_so_far(desk, quiet) -> None:
    """FALSIFIER: held only for a sentence already kept, the row closed before the turn recorded its rule."""
    owed = desk.hand(rb.IMID, "demand_letter")
    _turn_open(desk)
    with pytest.raises(handover_return.Refused, match=seat_note.STILL_OPEN):
        quiet(owed)


def test_a_quiet_ending_with_nothing_to_say_is_as_before(desk, quiet) -> None:
    owed = desk.hand(rb.IMID, "demand_letter")
    assert quiet(owed) == {"ok": True, "delivered": True} and desk.text(owed) == ""


def _owed(desk) -> list[str]:
    return [r["detail"] for r in smd_owed.open_items(desk.db)["owed"] if r["kind"] == smd_owed.KIND_RULE_UNRECORDED]


def test_another_persons_sentence_on_the_same_row_is_smds_one_item_not_the_readers(desk, monkeypatch) -> None:
    """Robin adds to Pat's request and states a rule: the one reply goes to Pat."""
    kept = desk.recorded(ROBIN, imid=ID2)
    other = desk.recorded(ROBIN, "Close a demand letter with the policy limit.", imid=ID2)
    owed = desk.hand(rb.IMID, "demand_letter")
    conn = sqlite3.connect(desk.db)
    with conn:
        env = json.loads(conn.execute("SELECT envelope_json FROM smd_owed WHERE id=?", (owed,)).fetchone()[0])
        env[rule_said.task_intake.ALSO] = [{"request_ref": ID2}]
        conn.execute("UPDATE smd_owed SET envelope_json=? WHERE id=?", (json.dumps(env), owed))
    conn.close()
    monkeypatch.setattr("workspace_broker.reply_binding.request_email", lambda ops, ref: {"sender": PARALEGAL})
    assert "From now on" not in desk.deliver(owed)["text"]
    [detail] = _owed(desk)
    assert kept in detail and other in detail and ROBIN in detail and "send them nothing" in detail


def test_a_store_that_cannot_be_read_at_delivery_holds_no_reply(desk, monkeypatch) -> None:
    kept = desk.recorded()
    owed = desk.hand(rb.IMID, "demand_letter")
    broken = rule_said.rule_store_read.Store(wording=None, usable=False)
    monkeypatch.setattr(rule_said.rule_store_read, "read_store", lambda: broken)
    assert desk.deliver(owed)["text"] == "Hi Pat,\n\nThe letter is filed."
    [detail] = _owed(desk)
    assert kept in detail and "could not be read" in detail


def test_no_longer_applies_is_not_said_once_the_same_words_are_in_force_again(desk) -> None:
    """Pat takes it back; Robin says the same for the same documents before Pat's reply goes."""
    kept = desk.recorded()
    desk.email(PARALEGAL, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    assert desk.undo(kept)["say"] == DONE
    owed = desk.hand(ID2, "demand_letter")
    again = desk.recorded(ROBIN, imid="<CAthird@mail.firm.example>")
    assert again != kept and "no longer applies" not in desk.deliver(owed)["text"]


def _now() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def _row(desk, owed: str) -> dict:
    conn = sqlite3.connect(desk.db)
    conn.row_factory = sqlite3.Row
    try:
        return dict(conn.execute("SELECT * FROM smd_owed WHERE id=?", (owed,)).fetchone())
    finally:
        conn.close()


def test_long_words_are_cut_and_the_sentence_still_fits_the_replys_check() -> None:
    say = rule_said.set_sentence("word " * 400, {"doc_kinds": list(rule_said.wording_rules_store.KINDS[:-1])})
    assert len(say) < 1024 and " ..." in say
    assert "for every document, for everyone" in rule_said.set_sentence(
        RULE, {"doc_kinds": list(rule_said.wording_rules_store.KINDS)}
    )


# -- one sentence, one rule; SMD told once ----------------------------------------------------------------------


@pytest.fixture
def prefer(desk, monkeypatch):
    """The workspace's own record of a sentence in Avery's emails, for demand letters."""
    monkeypatch.setattr(preference_record, "_row", lambda *a: {})
    monkeypatch.setattr(preference_record, "_theirs", lambda *a: (ATTORNEY, [rb.GRAPH_ID]))
    ask = {"owed_id": "01J0000000000000000000000A", "kind": "demand_letter", "signer": "Avery Quill"}
    return lambda quote, kind="demand_letter": preference_record.record_verb(
        desk.broker, "", {**ask, "quote": quote, "kind": kind}, 0, 0
    )


def test_the_workspace_does_not_keep_the_sentence_a_second_time(desk, prefer) -> None:
    """The Operator's turn owns it, whoever's documents it covers; words taken back stay taken back."""
    kept = desk.recorded(ATTORNEY)
    for quote in (RULE, RULE[:-1], "open with the total of the medical bills"):  # the whole sentence, or part of it
        got = prefer(quote)
        assert (got["already_recorded"], got["proposal_id"]) == (True, kept) and len(desk.store()) == 1
    desk.email(ATTORNEY, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    desk.email(ATTORNEY, RULE)
    got = prefer(RULE)
    assert got["accepted"] is False and "took these words back" in got["reason"]


@pytest.mark.parametrize("undone", [False, True])
def test_a_sentence_that_holds_another_rules_words_is_its_own(desk, prefer, undone: bool) -> None:
    """FALSIFIER: matched as part of the text, "Never open with the total" was dropped as already recorded."""
    first = "Open with the total of the medical bills."
    kept = desk.recorded(ATTORNEY, first)
    if undone:
        desk.email(ATTORNEY, UNDO, imid=ID2)
        desk.undo(kept)
        desk.install()
    desk.email(ATTORNEY, first, f"Never {first.lower()}")
    got = prefer(f"Never {first.lower()}")
    assert got["accepted"] is True and not got.get("already_recorded"), got


TOTAL = "open with the total of the medical bills"
FIRST, SECOND_LINE = "always put the medical total first in demand letters", "never cite case law in demand letters"


def test_lines_in_lower_case_with_no_full_stops_are_each_their_own_rule(desk) -> None:
    """FALSIFIER: glued, the first line's rule carried the second, the copy request and the sign-off."""
    desk.email(PARALEGAL, "hi scott", FIRST, SECOND_LINE, "also cc maria on this one", "thanks", "pat")
    for line in (FIRST, SECOND_LINE):
        assert desk.state(line, "demand_letter")["accepted"] is True
        desk.install()
    assert {r["text"] for r in desk.store().values()} == {FIRST, SECOND_LINE}


@pytest.mark.parametrize(
    "markup",
    [
        f'<p class="MsoNormal"><span lang="EN-US">In demand letters, please never\r\n{TOTAL}.</span></p>',
        f"<table><tr><td>In demand letters, please never {TOTAL}</td><td>Thanks</td></tr></table>",
        f"<table><tr><td>In demand letters, please never</td><td>{TOTAL}</td></tr></table>",
        f"<div>In demand letters, please never<blockquote>{TOTAL}</blockquote></div>",
        f"<div>In demand letters, please never<br>{TOTAL}.</div>",
    ],
)
def test_a_new_line_in_the_email_is_only_a_space_in_the_rule(desk, markup: str) -> None:
    desk.email(PARALEGAL, markup)
    assert desk.state(f"In demand letters, please never {TOTAL}", "demand_letter")["accepted"] is True


@pytest.mark.parametrize(
    "markup",
    [
        "From now on, open demand letters with the <b>medical bills</b>.",
        "In demand letters, <b><u>never</u></b>, ever open with the total.",
        "In demand letters, always write &#8220;<i>medical specials</i>&#8221; in full.",
        "In demand letters, send people to <a href='http://x.example'>x.example</a>, not the old site.",
    ],
)
def test_a_word_in_bold_or_a_link_changes_nothing_about_the_sentence(desk, markup: str) -> None:
    """FALSIFIER: "medical bills ." was not the sentence they wrote, and nobody heard of the rule."""
    said = html.unescape(re.sub(r"<[^>]+>", "", markup))
    desk.email(PARALEGAL, "Hi,", markup)
    assert desk.state(said, "demand_letter")["accepted"] is True
    desk.install()
    assert [r["text"] for r in desk.store().values()] == [said]


@pytest.mark.parametrize(
    "body",
    [
        "<pre>Mine.\n&gt; THEIRS\n</pre>",
        "<pre>Mine.\n\n-----Original Message-----\nFrom: Op\nTHEIRS\n</pre>",
        '<div style="white-space: pre-wrap">Mine.\nOn Mon, Dec 28, 2026 Op wrote:\nTHEIRS</div>',
        "<div>Mine.</div><hr><div><b>From:</b> Op<br>THEIRS</div>",
    ],
)
def test_quoted_words_are_never_the_senders_own(body: str) -> None:
    from workspace_broker import rule_record_verbs as verbs

    assert verbs._own_words(verbs._plain({"contentType": "html", "content": body})).split() == ["Mine."]


def test_a_plain_text_email_with_a_clear_sentence_is_recorded(desk) -> None:
    desk.email(PARALEGAL, uniqueBody={"contentType": "text", "content": f"Hi,\r\n\r\n{RULE}\r\nThanks\r\nPat"})
    assert desk.state(RULE, "demand_letter")["say"] == EVERYONE


def test_a_wrapped_sentence_taken_back_stays_taken_back(desk, prefer) -> None:
    """FALSIFIER: two ways of finding a sentence's ends, and the workspace kept again what the sender had undone."""
    said = "From now on, always put the medical total\r\nat the top of every demand letter."
    desk.email(ATTORNEY, "Hi,", said)
    kept = desk.state(" ".join(said.split()), "demand_letter")["proposal_id"]
    desk.install()
    desk.email(ATTORNEY, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    desk.email(ATTORNEY, "Hi,", said)
    got = prefer("always put the medical total at the top of every demand letter")
    assert got["accepted"] is False and "took these words back" in got["reason"]


@pytest.mark.parametrize("rule", ["No em dashes.", "Use Times New Roman.", "Cite these cases by year."])
def test_a_short_rule_is_recorded(desk, rule: str) -> None:
    """FALSIFIER: under twenty letters, or holding "these", a rule was SMD's to do by hand."""
    assert desk.recorded(PARALEGAL, rule, "memo") in desk.store()


@pytest.mark.parametrize(
    ("kind", "body", "quote"),
    [
        ("html", "<p>Put the date on the right in letters. Do the same in memos.</p>", None),
        ("text", "Put the date on the right in letters.\nDo the same in memos.", None),
        ("html", f"<p>In memos, please never:</p><ul><li>{TOTAL}</li><li>say accident</li></ul>", None),
        ("text", f"In memos, please never:\n- say accident\n- {TOTAL}\n\nPat", f"In memos, please never:\n- say accident\n- {TOTAL}"),
    ],
)  # fmt: skip
def test_a_rule_quoted_with_the_sentence_it_points_to_is_recorded_with_it(desk, kind: str, body: str, quote) -> None:
    quote = quote or " ".join(re.sub(r"<[^>]+>", " ", body).split())
    desk.email(PARALEGAL, uniqueBody={"contentType": kind, "content": body})
    out = desk.state(" ".join(quote.split()), "memo")
    assert out["accepted"] is True, out
    desk.install()
    (rule,) = desk.store().values()
    assert rule["text"].split() == quote.split()


THREE = ("open with bills", "use bold", "say accident")
LIST = {
    "html": "<p>Hi Quill:</p><p>Please never:</p><ul>{}</ul><p>Use footers.</p>".format(
        "".join(f"<li>{t}</li>" for t in THREE)
    ),
    "text": "Hi Quill:\n\nPlease never:\n- open with bills\n- use bold\n- say accident\n\nUse footers.\n",
}


@pytest.mark.parametrize("kind", ["html", "text"])
@pytest.mark.parametrize(
    "pieces", [["Please never:", "use bold"], ["Please never:", "use bold", "say accident"], ["Use footers."]]
)
def test_the_pieces_of_a_rule_are_recorded_joined_in_their_order(desk, kind: str, pieces: list[str]) -> None:
    """FALSIFIER: "use bold", under "Please never:", was recorded as the opposite rule."""
    desk.email(PARALEGAL, uniqueBody={"contentType": kind, "content": LIST[kind]})
    out = desk.state(pieces, "memo")
    assert out["accepted"] is True and " ".join(pieces).rstrip(".") in out["say"], out
    desk.install()
    assert [r["text"] for r in desk.store().values()] == [" ".join(pieces)]


@pytest.mark.parametrize(
    "pieces",
    [
        ["Please never:", "use italics"],
        ["use bold", "Please never:"],
        ["use bold", "use bold"],
        ["lease never:", "use bold"],
        ["Please never:", " "],
        ["Please never:", 7],
        [],
        None,
    ],
)
def test_a_piece_that_is_not_theirs_or_out_of_order_records_nothing(desk, pieces) -> None:
    desk.email(PARALEGAL, uniqueBody={"contentType": "html", "content": LIST["html"]})
    assert desk.state(pieces, "memo")["accepted"] is False
    smd._nothing_written(desk.broker)


def test_a_list_item_the_operator_recorded_is_not_kept_again_and_stays_taken_back(desk, prefer) -> None:
    desk.email(ATTORNEY, uniqueBody={"contentType": "html", "content": LIST["html"]})
    kept = desk.state(["Please never:", "use bold"], "demand_letter")["proposal_id"]
    desk.install()
    assert prefer("use bold")["proposal_id"] == kept
    desk.email(ATTORNEY, UNDO, imid=ID2)
    desk.undo(kept)
    desk.install()
    desk.email(ATTORNEY, uniqueBody={"contentType": "html", "content": LIST["html"]})
    assert "took these words back" in prefer("use bold")["reason"]


NEVER = "Never open with the total of the medical bills."
AT = [f"2026-11-{day:02d}T15:00:00Z" for day in (10, 11, 12)]


@pytest.mark.parametrize("again", [PARALEGAL, ROBIN])
@pytest.mark.parametrize("about", ["wording", "layout"])
def test_a_rule_said_again_after_its_opposite_wins_again(desk, again: str, about: str) -> None:
    """FALSIFIER: "Got it" was said, and the opposite rule, stated in between, still won. Whoever says it again, and
    whatever they declare it is about: it is the same rule."""
    first = desk.recorded(PARALEGAL, RULE, over={"receivedDateTime": AT[0]})
    other = desk.recorded(ATTORNEY, NEVER, imid=ID2, over={"receivedDateTime": AT[1]})
    desk.email(again, RULE, imid="<CAthird@mail.firm.example>", receivedDateTime=AT[2])
    out = desk.state(RULE, "demand_letter", about=about)
    latest = out["proposal_id"]
    assert out["accepted"] is True and out["say"] == EVERYONE and latest != first
    desk.install()
    smd._root(desk.broker, action="rule_record_probe", proposal_id=latest)
    kept = desk.store()
    assert set(kept) == {latest, other} | ({first} if again == ROBIN else set())
    assert max(kept, key=lambda i: kept[i]["at"]) == latest and kept[latest]["property"] == "voice"
    desk.undo(latest, "medical bills")
    if again == PARALEGAL:  # kept once, so taking it back takes all of it
        desk.install()
        assert desk.undo(latest, "medical bills")["say"] == DONE and set(desk.store()) == {other}


def test_a_rule_recorded_and_no_longer_installed_is_never_got_it(desk, monkeypatch) -> None:
    """The broker's own row says installed; the store, which the documents are written from, does not hold it."""
    kept = desk.recorded()
    monkeypatch.setattr(rule_said, "_rules", lambda: [])
    out = desk.state(RULE, "demand_letter")
    assert (out["accepted"], out["technical"]) == (False, True) and kept in out["reason"]


def test_words_are_the_rule_recorded_from_them() -> None:
    own = "Hi,\nOpen with the total. Never open with the total of the liens!\nFrom now on, skip Latin."
    same = rule_record_words.same_rule
    assert same(own, "open with the TOTAL", "Open with the total.")
    assert same(own, "the total of the liens", "Never open with the total of the liens!")
    assert same(own, "From now on, skip Latin.", "skip Latin"), "a wider quote at the same place"
    assert not same(own, "Never open with the total of the liens", "Open with the total"), "that stands elsewhere"


NEVER_TWO = "In demand letters, never:\n- use Latin\n- number the headings\n- say accident\nAsk me first.\n"


@pytest.mark.parametrize(
    ("quote", "recorded", "same"),
    [
        ("In demand letters, never: use Latin number the headings", "In demand letters, never: use Latin", True),
        ("In demand letters, never: use Latin number the headings", "In demand letters, never: number the headings", True),
        ("In demand letters, never: say accident", "In demand letters, never: number the headings say accident", True),
        ("In demand letters, never: - use Latin - number the headings", "In demand letters, never: number the headings", True),
        ("In demand letters, never: say accident", "In demand letters, never: number the headings", False),
        ("number the headings Ask me first.", "say accident Ask me first.", False),
    ],
)  # fmt: skip
def test_a_rule_is_known_by_its_pieces(quote: str, recorded: str, same: bool) -> None:
    """FALSIFIER: read as one stretch of the email, an item with its heading above another item was not its own rule."""
    assert rule_record_words.same_rule(NEVER_TWO, quote, recorded) is same
    assert rule_record_words.same_rule(NEVER_TWO, recorded, quote) is same


@pytest.mark.parametrize("undone", [False, True])
def test_the_whole_list_is_not_kept_when_its_second_item_was_recorded_or_taken_back(desk, prefer, undone) -> None:
    body = {"uniqueBody": {"contentType": "text", "content": NEVER_TWO}}
    desk.email(ATTORNEY, **body)
    kept = desk.state(["In demand letters, never:", "number the headings"], "demand_letter")["proposal_id"]
    desk.install()
    if undone:
        desk.email(ATTORNEY, UNDO, imid=ID2)
        desk.undo(kept)
        desk.install()
        desk.email(ATTORNEY, **body)
    got = prefer(["In demand letters, never:", "use Latin", "number the headings"])
    assert ("took these words back" in got["reason"]) if undone else (got["proposal_id"] == kept)


@pytest.mark.parametrize("before", [False, True])
def test_the_item_of_a_rule_sent_back_closes_when_that_rule_installs_and_no_other(desk, before: bool) -> None:
    """``before``: the rule was in the store already. The email's other rule stays SMD's."""
    if before:
        desk.recorded()
    for key in ("0a0a0a0a", "0b0b0b0b"):
        detail = f"rule stated; not the seat's to record: its words do not say it by themselves ({key})"
        ask = {"action": "smd_owed_record", "kind": smd_owed.KIND_RULE, "request_ref": rb.IMID, "detail": detail}
        smd._agent(desk.broker, **ask)
    desk.email(PARALEGAL, "Hi,", RULE)
    kept = desk.state(RULE, "demand_letter", sent_back="0b0b0b0b")["proposal_id"]
    assert len(smd_owed.open_items(desk.db)["owed"]) == (1 if before else 2), "open until it installs"
    desk.install()
    smd._root(desk.broker, action="rule_record_probe", proposal_id=kept)
    [left] = smd_owed.open_items(desk.db)["owed"]
    assert "0a0a0a0a" in left["detail"]


def test_smd_is_told_the_same_thing_about_an_email_once(desk) -> None:
    ask = {"action": "smd_owed_record", "kind": smd_owed.KIND_RULE, "request_ref": rb.IMID, "detail": "rule stated; x"}
    for _ in range(2):
        assert smd._agent(desk.broker, **ask)["smd_told"] is True
    assert len(smd_owed.open_items(desk.db)["owed"]) == 1


def test_a_rule_the_seat_records_does_not_close_another_rules_item(desk) -> None:
    """FALSIFIER: one email, two rules, one for SMD: the other's install closed SMD's item."""
    detail = "rule stated; not the seat's to record: it is about what is sent; record it by hand"
    ask = {"action": "smd_owed_record", "kind": smd_owed.KIND_RULE, "request_ref": rb.IMID, "detail": detail}
    smd._agent(desk.broker, **ask)
    kept = desk.recorded()
    smd._root(desk.broker, action="rule_record_probe", proposal_id=kept)
    assert [r["detail"] for r in smd_owed.open_items(desk.db)["owed"]] == [detail]


# -- a kind of document not on the list: the rule's own words name it --------------------------------------------

COMPEL = "Every motion to compel should attach the meet and confer letter."


def _laid(tmp_path, kind: str, name: str = "") -> tuple[str, str]:
    """rules.txt as laid before the Worker for a ``kind`` ``name`` signs: (in scope, for other documents)."""
    from document_deliverables.plumbing import library

    files = {
        rel: path.read_text()
        for rel in (library.WORDING, library.LAYOUT)
        if (path := rule_undo.rule_store_read.spec_dir() / rel.removeprefix(library.SPECS)).is_file()
    }
    library._rules(files, kind, library.Whose(name.casefold(), name), tmp_path / "rules.txt")
    here, _, elsewhere = (tmp_path / "rules.txt").read_text().partition(library.OTHER_KINDS)
    return here, elsewhere


def test_a_rule_for_a_kind_not_on_the_list_is_kept_laid_and_taken_back(desk, tmp_path) -> None:
    """From the sentence to the rules before the Worker. FALSIFIER: refused, and left for SMD."""
    desk.email(PARALEGAL, "Hi,", COMPEL)
    out = desk.state(COMPEL, NAMED)
    assert out["say"] == f'Got it. From now on, for everyone here: "{COMPEL[:-1]}". {rule_said.CORRECT_ME}'
    desk.install()
    assert desk.store()[out["proposal_id"]]["doc_kinds"] == [NAMED]
    for kind in ("motion_to_compel", "gadget_schedule.short", "memo"):  # the agent reads the words and judges
        assert COMPEL in _laid(tmp_path, kind)[0], kind
    desk.state(COMPEL, NAMED)  # said twice, kept once
    desk.install()
    assert list(desk.store()) == [out["proposal_id"]]
    desk.email(PARALEGAL, UNDO, imid=ID2)
    assert desk.undo(out["proposal_id"])["accepted"] is True
    desk.install()
    assert desk.store() == {} and COMPEL not in "".join(_laid(tmp_path, "motion_to_compel"))


def test_beside_an_ordinary_kind_both_are_said_and_kept(desk, tmp_path) -> None:
    text = "In every pleading and every memo, spell out the court's full name."
    desk.email(PARALEGAL, text)
    out = desk.state(text, "memo", NAMED)
    assert "for every memo and every document the rule itself names, for everyone here" in out["say"]
    desk.install()
    assert desk.store()[out["proposal_id"]]["doc_kinds"] == ["memo", NAMED]
    assert text in _laid(tmp_path, "answer")[0] and text in _laid(tmp_path, "memo")[0]


@pytest.mark.parametrize("again", [PARALEGAL, ATTORNEY], ids=["the_same_person", "a_colleague"])
@pytest.mark.parametrize("kinds", [("mediation_brief", NAMED), ("memo", "mediation_brief"), ("memo",)])
def test_said_again_with_other_kinds_beside_it_it_is_one_rule(desk, again, kinds) -> None:
    """The words say which documents, so what is declared beside them makes no second rule. FALSIFIER: two are
    kept, and one is still in force after the person is told it no longer applies."""
    text = "Every brief should open with the issues list."
    kept = desk.recorded(PARALEGAL, text, NAMED)
    desk.email(again, text, imid=ID2)
    out = desk.state(text, *kinds)
    assert (out["already_recorded"], out["proposal_id"]) == (True, kept)
    desk.install()
    assert list(desk.store()) == [kept]


def test_a_rule_taken_back_while_the_same_words_still_stand_is_never_said_to_be_gone(desk) -> None:
    """Pat's is for briefs of one kind, a colleague's goes by its words: both reach that brief. FALSIFIER: an
    administrator is told it no longer applies, and it does."""
    text = "Every brief should open with the issues list."
    pats = desk.recorded(PARALEGAL, text, "mediation_brief")
    colleagues = desk.recorded(ATTORNEY, text, NAMED, imid=ID2)
    desk.email(ADMIN, UNDO, imid="<CAthird@mail.firm.example>")
    assert desk.undo(pats)["wait"] is True
    desk.install()
    out = desk.undo(pats)
    assert (out["accepted"], out["to_smd"]) == (False, True) and list(desk.store()) == [colleagues]


def test_every_kind_already_covers_the_documents_a_rule_names(desk) -> None:
    text = "Spell out dates in everything you make."
    desk.email(PARALEGAL, text)
    out = desk.state(text, *EVERY, NAMED)
    assert "for every document, for everyone here" in out["say"]
    desk.install()
    assert set(desk.store()[out["proposal_id"]]["doc_kinds"]) == set(EVERY)


def test_a_name_that_is_neither_a_kind_nor_the_one_value_is_not_kept(desk) -> None:
    desk.email(PARALEGAL, COMPEL)
    assert desk.state(COMPEL, "motion_to_compel")["to_smd"] is True
    smd._nothing_written(desk.broker)


def test_a_layout_rule_by_its_words_reaches_the_agents_and_lays_out_no_kind(desk, tmp_path) -> None:
    text = "In every complaint, leave two blank lines before the court name."
    desk.recorded(PARALEGAL, text, NAMED, "memo", about="layout")
    layout = rule_undo.rule_store_read.spec_dir() / "classes/work_product/layout.json"
    [rule] = json.loads(layout.read_text())["rules"]
    reached = {k for c in rule["compiled"] for k in c.get("doc_classes", rule["doc_classes"])} | set(
        rule["doc_classes"]
    )
    assert reached and reached <= {"memo", NAMED}
    assert text in _laid(tmp_path, "complaint")[0]


def test_an_attorneys_own_rule_by_its_words_is_not_shown_for_another(desk, tmp_path) -> None:
    desk.email(ATTORNEY, COMPEL)
    out = desk.state(COMPEL, NAMED, whose="Avery Quill")
    assert out["accepted"] is True and "every named" not in out["say"] and "for your documents" in out["say"]
    desk.install()
    assert COMPEL in _laid(tmp_path, "motion_to_compel", "Avery Quill")[0]
    assert COMPEL not in "".join(_laid(tmp_path, "motion_to_compel", "Blake Orr"))


@pytest.mark.parametrize(("seats", "workspaces"), [(NAMED, "gadget_schedule"), (NAMED, "memo"), ("memo", "gadget")])
def test_the_workspace_and_the_turn_never_keep_one_sentence_under_two_kinds(desk, prefer, seats, workspaces) -> None:
    kept = desk.recorded(ATTORNEY, COMPEL, seats)
    got = prefer(COMPEL, workspaces)
    assert (got["already_recorded"], got["proposal_id"]) == (True, kept) and len(desk.store()) == 1


@pytest.mark.parametrize(
    ("kind", "said"),
    [
        ("demand_letter", {}),
        (wording_rules_store.OPERATOR_EMAILS, {"about": wording_rules_store.ABOUT_EMAILS}),
    ],
)
def test_smd_takes_back_one_rule_kept_for_everyone_and_leaves_the_rest(desk, kind: str, said: dict) -> None:
    """FALSIFIER: the removal asked for an attorney's name, so a rule kept for everybody could never be removed."""
    other = desk.recorded(ATTORNEY, "Always state the date of loss first.", imid=ID2)
    text = "When you email us, start a new paragraph for each topic." if said else RULE
    wrong = desk.recorded(PARALEGAL, text, kind, **said)
    ask = {"kind": kind, "everyone": True}
    purge = {"action": preference_purge.VERB, **ask}
    assert smd._root(desk.broker, **purge, confirm=True)["accepted"] is False, "never every rule at once"
    assert smd._root(desk.broker, **purge, id=wrong, attorney="Avery Quill")["accepted"] is False
    assert smd._root(desk.broker, **purge, id=wrong)["ids"] == {"voice": [wrong]}
    assert set(desk.store()) == {other, wrong}, "a dry run removes nothing"
    assert smd._root(desk.broker, **purge, id=wrong, confirm=True)["accepted"] is True
    probe = {"action": preference_purge.PROBE, **ask, "id": wrong}
    assert smd._root(desk.broker, **probe)["remaining"] == [wrong]
    desk.install()
    assert smd._root(desk.broker, **probe)["remaining"] == [] and set(desk.store()) == {other}


def test_a_rule_named_under_another_kind_or_owner_is_never_called_gone(desk) -> None:
    """FALSIFIER: the id was looked for among the kind's rules alone, so the probe said gone of a rule still kept."""
    everyone, both = desk.recorded(), (preference_purge.VERB, preference_purge.PROBE)
    for ask in ({"everyone": True, "kind": "memo"}, {"attorney": "Avery Quill", "kind": "demand_letter"}):
        for action in both:
            said = smd._root(desk.broker, action=action, **ask, id=everyone, confirm=True)
            assert said["accepted"] is False and everyone in said["reason"], said
    assert set(desk.store()) == {everyone}

    # Not installed yet: the removal says so instead of doing nothing, and the probe counts it.
    desk.email(ATTORNEY, "Hi,", "Always state the date of loss first.", imid=ID2)
    coming = desk.state("Always state the date of loss first.", "demand_letter")["proposal_id"]
    ask = {"everyone": True, "kind": "demand_letter", "id": coming}
    assert "not installed yet" in smd._root(desk.broker, action=both[0], **ask, confirm=True)["reason"]
    assert smd._root(desk.broker, action=both[1], **ask)["remaining"] == [coming]
    assert smd._root(desk.broker, action=both[1], **{**ask, "kind": "memo"})["accepted"] is False

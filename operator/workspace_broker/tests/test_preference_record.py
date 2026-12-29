"""preference_record: a sentence the signing attorney wrote in their own revision request, kept as their rule for
the kind, on SMD's recorder's checks and install path; and preference_purge, SMD's removal of those rules. Every
name, address and sentence here is invented."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from operator_connector_sdk.library import roster as attorney_roster

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import test_reply_binding as rb
import test_rule_record_by_smd as smd
import test_rule_retire_by_smd as rr
from test_rule_retire_by_smd import seat  # noqa: F401 - the real intake and applier, a fixture
from workspace_broker import handover, preference_marker, preference_purge, preference_record, rule_store_read, smd_owed
from workspace_broker.rule_record_verbs import RULE_RECORDED_BY_SMD_ACTION_TYPE

ATTORNEY = rb.ADMIN
NAME = "Avery  Quill"
OTHER = "Morgan Vale"
PARALEGAL = "assist@firm.example"
KIND = "discovery_response"
SAYS = "Put the verification on its own page in every response we serve."
SAYS_TOO = "Number the general objections and refer to them by number afterwards."
FIX = "Fix the date in the second paragraph."
REQUEST = "AAMkREQUEST0000000001="


def _html(*lines: str) -> str:
    return "<html><body>" + "".join(f"<p>{line}</p>" for line in lines) + "</body></html>"


@pytest.fixture(autouse=True)
def seat_files(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(handover, "switched_on", lambda: frozenset({"could_not_reply", "change_to_filed"}))
    roster = tmp_path / "attorneys"
    roster.mkdir()
    (roster / attorney_roster.FILE_NAME).write_text(
        json.dumps(
            {
                "schema_version": 1,
                "attorneys": [
                    {"name": "Avery Quill", "emails": [ATTORNEY]},
                    {"name": OTHER, "emails": ["other@firm.example"]},
                ],
                "staff_signers": [{"name": "Robin Ledger", "signs": {"letters": {"name": "Robin Ledger"}}}],
            }
        )
    )
    monkeypatch.setenv(attorney_roster.DIR_ENV, str(roster))
    specs = tmp_path / "specs"
    monkeypatch.setattr(rule_store_read, "spec_dir", lambda: specs)


def _seat(tmp_path: Path, unique: str = "", body: str = "", **over):
    unique = unique or _html("Hi,", SAYS, FIX, "Thanks")
    mail = {"subject": "RE: Responses", "body": {"contentType": "html", "content": body or unique}}
    box = rb.FakeMailbox(**{**mail, "uniqueBody": {"contentType": "html", "content": unique}, **over})
    broker = rb._broker(tmp_path, box)
    smd._spool(broker, tmp_path)
    path = broker.audit_db_path
    assert smd_owed.owe_not_fulfilled(path, lambda r: "row", REQUEST, "looking_into") is True
    conn = sqlite3.connect(path)
    try:
        with conn:
            owed = conn.execute("SELECT id FROM smd_owed WHERE request_ref = ?", (REQUEST,)).fetchone()[0]
            claim = rb._iso(rb.NOW + timedelta(minutes=5))
            conn.execute(
                "UPDATE smd_owed SET request_graph_id=?, conversation_id=?, claimed_at=? WHERE id=?",
                (rb.GRAPH_ID, "CONV-1", claim, owed),
            )
    finally:
        conn.close()
    return broker, box, owed


def _ask(broker, owed: str, **over) -> dict:
    req = {"action": "preference_record", "owed_id": owed, "quote": SAYS, "kind": KIND, "signer": "Avery Quill"}
    return smd._root(broker, **{**req, **over})


def _refused(out: dict, why: str, broker) -> None:
    assert out["accepted"] is False and why in out["reason"] and out["technical"] is False, out
    smd._nothing_written(broker)


def _store(tmp_path: Path, rules: list[dict], ids: int = 0) -> None:
    """A vouched installed store: ``rules`` in wording.json, and ``ids`` rules in the voice property's spec."""
    specs = tmp_path / "specs"
    (specs / "classes" / "work_product").mkdir(parents=True, exist_ok=True)
    wording = json.dumps({"rules": rules}).encode()
    spec = "".join(f"- [rule {i:08x}] (x)\n" for i in range(ids)).encode()
    (specs / rule_store_read.WORDING_REL).write_bytes(wording)
    (specs / "voice.md").write_bytes(spec)
    manifest = {
        "wordings": {rule_store_read.WORDING_REL: {"sha256": hashlib.sha256(wording).hexdigest()}},
        "specs": {
            "voice.md": {"class": "work_product", "property": "voice", "sha256": hashlib.sha256(spec).hexdigest()}
        },
    }
    (specs / "manifest.json").write_text(json.dumps(manifest))


def _kept(
    rule_id: str, attorney: str = "Avery Quill", kind: str = KIND, by: str = preference_marker.APPLIED_AS
) -> dict:
    return {
        "rule_id": rule_id,
        "text": "x",
        "doc_kinds": [kind],
        "attorney": attorney,
        "applied_by": by,
        "property": "voice",
    }


# -- the path that works --------------------------------------------------------------------------------------


def test_the_signers_sentence_is_kept_as_their_rule_for_the_kind(tmp_path: Path) -> None:
    broker, box, owed = _seat(tmp_path)
    out = _ask(broker, owed)
    assert out["accepted"] is True and out["already_recorded"] is False, out
    [sub] = smd._runs(broker)
    adj = sub["adjustment"]
    assert (adj["text"], adj["applied_by"], adj["doc_kinds"], adj["attorney"]) == (
        SAYS,
        preference_marker.APPLIED_AS,
        [KIND],
        "Avery Quill",
    )
    assert smd._actors(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE) == [(preference_marker.MARK, "agent")]
    [audit] = rb._rows(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE)
    assert audit["stated_in_revision"] is True and SAYS not in json.dumps(audit)
    assert box.replies() == [] and box.bodies == [], "nothing is sent to anyone"


def test_the_install_row_is_marked_and_another_rules_is_not(tmp_path: Path) -> None:
    """FALSIFIER: without the mark on the install row the firm's feed shows a second line for one act."""
    broker, _, owed = _seat(tmp_path)
    smd._installed(broker, _ask(broker, owed))
    assert smd._actors(broker, "ESTABLISHMENT_RESULT") == [(preference_marker.MARK, "agent")]
    (tmp_path / "other").mkdir()
    other, _ = smd._seat(tmp_path / "other")
    smd._installed(other, smd._record(other))
    assert smd._actors(other, "ESTABLISHMENT_RESULT") == [("operator", "agent")]


def test_asked_again_it_is_recorded_once(tmp_path: Path) -> None:
    """A lost answer retried, before and after the install: one rule."""
    broker, _, owed = _seat(tmp_path)
    first = _ask(broker, owed)
    again = _ask(broker, owed)
    assert again["accepted"] is True and again["already_recorded"] is True
    assert again["proposal_id"] == first["proposal_id"] and len(smd._runs(broker)) == 1
    smd._installed(broker, first)
    assert _ask(broker, owed)["already_recorded"] is True and len(smd._runs(broker)) == 1


def test_two_sentences_that_disagree_are_both_kept_the_later_last(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path, unique=_html(SAYS, SAYS_TOO))
    a, b = _ask(broker, owed), _ask(broker, owed, quote=SAYS_TOO)
    assert a["accepted"] and b["accepted"] and a["proposal_id"] != b["proposal_id"]
    runs = smd._runs(broker)
    assert [r["adjustment"]["text"] for r in runs if r["run_id"] in (a["run_id"], b["run_id"])] or len(runs) == 2


# -- not theirs to keep ---------------------------------------------------------------------------------------


def test_words_they_did_not_write_are_not_kept(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path)
    _refused(_ask(broker, owed, quote="Always attach every exhibit in date order to each response."), "appear", broker)


def test_a_sentence_only_in_the_quoted_history_is_not_kept(tmp_path: Path) -> None:
    quoted = _html("Hi,", FIX) + f"<blockquote>From: someone<br>{SAYS}</blockquote>"
    broker, _, owed = _seat(tmp_path, unique=_html("Hi,", FIX), body=quoted)
    _refused(_ask(broker, owed), "appear", broker)


def test_words_below_a_forwarded_header_are_not_kept(tmp_path: Path) -> None:
    below = _html("See below.", "---------- Forwarded message ---------", "From: Opposing Counsel", SAYS)
    broker, _, owed = _seat(tmp_path, unique=below, subject="FW: Responses")
    _refused(_ask(broker, owed), "appear", broker)


def test_a_paralegals_request_is_not_kept(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path, **{"from": {"emailAddress": {"address": PARALEGAL}}})
    _refused(_ask(broker, owed), "not an attorney", broker)


@pytest.mark.parametrize("signer", ["Robin Ledger", OTHER])
def test_a_sentence_on_a_document_another_signs_is_not_kept(tmp_path: Path, signer: str) -> None:
    """A staff signer's document, or another attorney's: the requester is not who signs it."""
    broker, _, owed = _seat(tmp_path)
    _refused(_ask(broker, owed, signer=signer), "not the attorney who signs", broker)


def test_the_pieces_of_a_rule_are_kept_joined_in_their_order(tmp_path: Path) -> None:
    lines = ("For every response, please never:", "put the verification on the last page")
    broker, _, owed = _seat(tmp_path, unique=_html("Hi,", *lines, "Thanks"))
    for wrong in (list(reversed(lines)), [lines[0], "number the pages"], [lines[0], " "], []):
        _refused(_ask(broker, owed, quote=wrong), "", broker)
    assert _ask(broker, owed, quote=list(lines))["accepted"] is True
    [sub] = smd._runs(broker)
    assert sub["adjustment"]["text"] == " ".join(lines)
    assert _ask(broker, owed, quote=list(lines))["already_recorded"] is True


LONG = "Use the long form. " * 20


@pytest.mark.parametrize(("quote", "why"), [("  ", "empty"), (LONG, "300"), ([LONG[:189], LONG[:189]], "300")])
def test_empty_or_too_long_is_not_kept(tmp_path: Path, quote: str | list[str], why: str) -> None:
    broker, _, owed = _seat(tmp_path, unique=_html(LONG, LONG))
    _refused(_ask(broker, owed, quote=quote), why, broker)


def test_a_sixth_for_the_attorney_and_kind_is_not_kept(tmp_path: Path) -> None:
    """FALSIFIER: without the per-attorney count one attorney's corrections crowd out every other rule."""
    _store(tmp_path, [_kept(f"{i:08x}") for i in range(5)])
    broker, _, owed = _seat(tmp_path)
    _refused(_ask(broker, owed), "already kept", broker)
    _store(tmp_path, [_kept(f"{i:08x}") for i in range(4)] + [_kept("0000000f", attorney=OTHER)])
    assert _ask(broker, owed)["accepted"] is True, "another attorney's do not count"


def test_none_are_kept_once_the_property_holds_thirty(tmp_path: Path) -> None:
    _store(tmp_path, [], ids=30)
    broker, _, owed = _seat(tmp_path)
    _refused(_ask(broker, owed), "30", broker)
    _store(tmp_path, [], ids=28)
    assert _ask(broker, owed)["accepted"] is True


def test_only_root_may_call_it(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path)
    with pytest.raises(PermissionError):
        smd._agent(broker, action="preference_record", owed_id=owed, quote=SAYS, kind=KIND, signer="Avery Quill")


def test_the_roster_is_read_by_its_one_reader_by_email_and_staff_carry_none(tmp_path: Path) -> None:
    assert preference_record.attorney_by_email(ATTORNEY.upper()) == "Avery Quill"
    assert preference_record.attorney_by_email(PARALEGAL) is None
    path = attorney_roster.roster_dir() / attorney_roster.FILE_NAME
    path.write_text(
        json.dumps({"attorneys": [{"name": "A", "emails": [ATTORNEY]}, {"name": "B", "emails": [ATTORNEY]}]})
    )
    assert preference_record.attorney_by_email(ATTORNEY) is None, "a roster that does not validate names nobody"
    assert preference_record.attorney_by_email(ATTORNEY, tmp_path / "none") is None, "no roster installed"


# -- the removal ----------------------------------------------------------------------------------------------


def test_the_purge_removes_only_their_kept_rules_and_says_when_they_are_gone(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path)
    out = _ask(broker, owed)
    smd._installed(broker, out)
    rid = out["proposal_id"]
    keep = [_kept(rid), _kept("0000000e", by="team@smd.services"), _kept("0000000d", kind="discovery_set")]
    _store(tmp_path, keep, ids=0)
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    dry = smd._root(broker, **ask)
    assert dry["dry_run"] is True and dry["ids"] == {"voice": [rid]}
    assert len(smd._runs(broker)) == 1, "a dry run spools nothing"
    live = smd._root(broker, **ask, confirm=True)
    withdraw = [r for r in smd._runs(broker) if r.get("withdraw")]
    assert [w["withdraw"]["ids"] for w in withdraw] == [[rid]] and withdraw[0]["scope"] == "firm_retire"
    probe = {"action": "preference_purge_probe", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **probe)["remaining"] == [rid]
    _store(tmp_path, keep[1:])
    after = smd._root(broker, **probe)
    assert after["remaining"] == [] and after["settled"] == live["run_ids"]
    assert broker.establishment.pending.get(rid) is None, "the sentence's row is gone with it"
    [row] = rb._rows(broker, preference_purge.ACTION_TYPE)
    assert row["ids"] == [rid] and SAYS not in json.dumps(row)


def test_end_to_end_the_real_intake_withdraws_only_the_stated_rule_and_refuses_any_other(seat) -> None:
    """The broker's purge, the root intake's withdraw and the real applier; the store read back."""
    broker, intake, _ = seat
    rr._install(intake, rr.SURVIVOR, attorney="Avery Quill", applied_by=preference_marker.APPLIED_AS)
    rr._install(intake, rr.OTHER, attorney="Avery Quill")  # one SMD recorded by hand: never withdrawn
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    live = smd._root(broker, **ask, confirm=True)
    assert live["ids"] == {"voice": [rr.SURVIVOR]}, live
    [run] = live["run_ids"]
    assert intake.process_run(broker.establishment.runs_dir / run)["status"] == "installed"
    assert rr._wording_ids() == [rr.OTHER] and rr._body_ids() == {rr.OTHER}
    probe = smd._root(broker, action="preference_purge_probe", attorney=NAME, kind=KIND)
    assert probe["remaining"] == [] and probe["settled"] == [run]
    assert len(rb._rows(broker, preference_purge.ACTION_TYPE)) == 1

    # A run naming a rule nobody stated in a revision is refused whole by root, whatever the broker said.
    rr._install(intake, rr.DUPLICATE, text="Close every letter with the attorney's direct line.")
    forged = preference_purge._spool(broker.establishment, "voice", [rr.OTHER], KIND)
    out = intake.process_run(broker.establishment.runs_dir / forged)
    assert out["status"] == "rejected" and "not stated in a revision" in out["reasons"][0], out
    assert rr._wording_ids() == [rr.OTHER, rr.DUPLICATE]


# -- what the root's store can hold, failed installs, an unread log (rev-4, 2026-12-22) -----------------------


@pytest.mark.parametrize("kind", ["Complaint!", "", "1fee", "x" * 60])
def test_a_malformed_kind_is_refused_before_anything_is_written(tmp_path: Path, kind: str) -> None:
    """FALSIFIER: a kind passed the broker, showed its feed line, and the root then refused the install."""
    from shared import wording_rules

    assert wording_rules.reach_fields({"doc_kinds": [kind]}, "x")[1], "the root refuses it too"
    broker, _, owed = _seat(tmp_path)
    _refused(_ask(broker, owed, kind=kind), "must be given", broker)
    assert smd._actors(broker, RULE_RECORDED_BY_SMD_ACTION_TYPE) == [], "no feed line for it"


@pytest.mark.parametrize(
    ("named", "kept_as"),
    [("complaint", "complaint"), ("gadget_waiver", "gadget_waiver"), ("demand_letter.pre_suit", "demand_letter")],
)
@pytest.mark.parametrize("about", ["wording", "layout"])
def test_a_rule_about_any_kind_is_kept_installed_and_laid_for_its_attorney_alone(
    tmp_path: Path, seat, named: str, kept_as: str, about: str
) -> None:
    """From the sentence in the thread, through the real intake and applier, to the rules the Worker is laid. The
    invented kind is in no list anywhere. FALSIFIER: only ten typed kinds were kept; any other was dropped."""
    from eight.plumbing import library

    says = "Put two blank lines before the court name." if about == "layout" else SAYS
    _, intake, _ = seat
    (tmp_path / "ask").mkdir()
    broker, _, owed = _seat(tmp_path / "ask", unique=_html("Hi,", says, FIX))
    out = _ask(broker, owed, quote=says, kind=named, about=about)
    assert out["accepted"] is True, out
    done = intake.process_run(broker.establishment.runs_dir / out["run_id"])
    assert done["status"] == "installed", done

    files = {
        rel: path.read_text()
        for rel in (library.WORDING, library.LAYOUT)
        if (path := tmp_path / "specs" / rel.removeprefix(library.SPECS)).is_file()
    }
    dest = tmp_path / "rules.txt"

    def laid(kind: str, name: str) -> tuple[str, str]:
        library._rules(files, kind, library.Whose(name.casefold(), name), dest)
        here, _, elsewhere = dest.read_text().partition(library.OTHER_KINDS)
        return here, elsewhere

    theirs, elsewhere = laid(named, "Avery Quill")
    assert says in theirs and not elsewhere
    assert says not in "".join(laid(named, OTHER)), "never on another attorney's document"
    theirs, elsewhere = laid("memo", "Avery Quill")
    assert says not in theirs and f"(recorded for {kept_as})" in elsewhere


def test_what_a_sentence_is_about_is_a_property_the_root_takes() -> None:
    from shared import wording_rules

    assert set(preference_record.ABOUT.values()) <= set(wording_rules.PROPERTIES)


def test_a_layout_sentence_is_kept_under_the_stores_layout_property(tmp_path: Path) -> None:
    broker, _, owed = _seat(tmp_path)
    out = _ask(broker, owed, about="layout")
    assert out["accepted"] is True, out
    [row] = smd._proposals(broker)
    assert json.loads(row["subject_json"])["property"] == "format"
    (tmp_path / "b").mkdir()
    broker2, _, owed2 = _seat(tmp_path / "b")
    _refused(_ask(broker2, owed2, about="tone"), "about must be", broker2)


def _failed_one(tmp_path: Path):
    broker, _, owed = _seat(tmp_path, unique=_html("Hi,", SAYS, SAYS_TOO, FIX))
    out = _ask(broker, owed)
    probe = smd._installed(broker, out, status="rejected")
    assert probe["installed_at"] is None and probe["install_failed"], probe
    return broker, owed, out["proposal_id"]


def test_a_failed_install_counts_toward_no_cap(tmp_path: Path) -> None:
    """FALSIFIER: a rule the root refused held its attorney's place forever."""
    broker, owed, _ = _failed_one(tmp_path)
    _store(tmp_path, [_kept(f"{i:08x}") for i in range(4)])
    assert preference_record.held(broker, "Avery Quill", KIND) == {f"{i:08x}" for i in range(4)}
    assert _ask(broker, owed, quote=SAYS_TOO)["accepted"] is True


def test_the_purge_removes_a_failed_install_and_the_probe_then_finds_nothing(tmp_path: Path) -> None:
    """FALSIFIER: a failed install was in no store the purge read, so the probe exited 1 for good."""
    broker, owed, rid = _failed_one(tmp_path)
    _store(tmp_path, [])
    probe = {"action": "preference_purge_probe", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **probe)["remaining"] == [rid]
    ask = {"action": "preference_purge", "attorney": NAME, "kind": KIND}
    assert smd._root(broker, **ask)["failed"] == [rid]
    assert broker.establishment.pending.get(rid) is not None, "a dry run deletes nothing"
    live = smd._root(broker, **ask, confirm=True)
    assert live["failed"] == [rid] and live["run_ids"] == []
    assert broker.establishment.pending.get(rid) is None
    assert smd._root(broker, **probe)["remaining"] == []
    [row] = rb._rows(broker, preference_purge.ACTION_TYPE)
    assert row["ids"] == [rid] and SAYS not in json.dumps(row)
    assert _ask(broker, owed)["accepted"] is True, "once purged, the sentence may be kept again"


def test_an_audit_log_that_cannot_be_read_shows_no_second_line_and_counts_nothing(tmp_path: Path) -> None:
    """FALSIFIER: an unread log read as "not marked", and the install's row showed a second line; read as marked,
    a firm-confirmed rule's own line was hidden (rev-4)."""
    gone = str(tmp_path / "no-such.db")
    assert preference_marker.mark_of(gone, run_id="r1") is None
    with pytest.raises(preference_marker.LogUnread):  # no row rather than a guessed one, either way
        preference_marker.result_row(gone, "r1", {"status": "installed"})
    real = tmp_path / "audit.db"
    sqlite3.connect(real).close()  # a file with no audit table: the query fails
    assert preference_marker.mark_of(str(real), run_id="r1") is None
    assert preference_marker.mark_of(None, run_id="r1") is False
    (tmp_path / "s").mkdir()
    broker, owed, rid = _failed_one(tmp_path / "s")
    broker.audit_db_path = gone
    with pytest.raises(preference_record.RecordRefused, match="audit log"):
        preference_record.waiting(broker, "Avery Quill", KIND)


def test_a_result_read_while_the_log_is_unread_writes_no_row_and_is_read_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Neither a second line for a stated rule nor a hidden line for a confirmed one: the result waits."""
    other, _ = smd._seat(tmp_path)
    out = smd._record(other)
    result = other.establishment.results_dir / f"{out['run_id']}.json"
    result.write_text(json.dumps({"status": "installed", "phase": "install", "scope": "firm_adjust"}))
    real = preference_marker.mark_of
    monkeypatch.setattr(preference_marker, "mark_of", lambda *_a, **_k: None)
    with pytest.raises(OSError):
        other.establishment.status({"run_id": out["run_id"]})
    assert result.is_file() and smd._actors(other, "ESTABLISHMENT_RESULT") == []
    monkeypatch.setattr(preference_marker, "mark_of", real)
    other.establishment.status({"run_id": out["run_id"]})
    assert smd._actors(other, "ESTABLISHMENT_RESULT") == [("operator", "agent")], "the confirmed rule's line"

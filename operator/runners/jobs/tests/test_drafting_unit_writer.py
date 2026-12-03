"""A change's touched units are written by the first draft's writer; nothing else is sent or moved.

The falsifiers (every name, number and sentence invented):

1. One touched unit of twelve: one model call, and the other eleven come back
   byte for byte and are never sent.
2. A touched unit whose words fail the first draft's check gets one repair;
   failing again, it holds with the closed reason ``check_failed`` and keeps
   its filed text.
3. A first draft through ``compose`` sends exactly the bytes it sent before
   this writer existed, built directly or through ``finish.writer``.
5. Words that pass the free checks go to the first draft's model audit over
   the unit's own records; a finding gets the one repair, audited again.
4. A touched unit with no records in scope is never sent: it holds ``unread``
   (nothing in scope) or ``over_cap`` (every page over its cap), and a run
   priced over the caller's cap holds every touched unit ``over_cap`` at $0.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from drafting_testkit import make_inputs
from jobs.drafting import compose, finish, firm as drafting_firm, response_scope as rs, unit_writer as uw

#: The digest of every request a first draft's compose and format repair sent
#: for the fixed inputs below, taken on the code before ``write_units`` existed
#: (feat/job-runner-reader at 684fce379). A change to it changes what every
#: first draft sends the model.
FIRST_DRAFT_REQUESTS = "03beacfa7ee978acacba7a570663b1c11c20996d40cf78027cac3b7a82925e4e"
CORPUS = "Seen at Exampletown Clinic on 2025-03-04 for neck pain after the collision, and released the same day."
GOOD = "Responding Party was seen at Exampletown Clinic on 2025-03-04 for neck pain."
#: A 40+ character quotation the record does not hold: the mechanical check refuses it.
BAD = 'Responding Party states "the clinic kept her overnight for observation and scans" as recorded.'


#: An audit that finds nothing: no rows, and the closing tally.
PASS = "No findings.\n\nSUPPORTED=1 DRIFTS=0 INVENTED=0 ARITHMETIC=0"


def finding(claim: str) -> str:
    """An audit reply with one invented-fact row, then the tally."""
    return f"| {claim} | INVENTED | not in the records |\n\nSUPPORTED=0 DRIFTS=0 INVENTED=1 ARITHMETIC=0"


class Door:
    """A doorway that answers each write with the next scripted text, each
    audit with the next of ``audits`` (else ``PASS``), and keeps what was sent:
    writes in ``sent``, audits in ``audited``."""

    def __init__(self, answers: list[Any] | None = None, audits: list[str] | None = None) -> None:
        self.answers = list(answers or [])
        self.audits = list(audits or [])
        self.sent: list[dict[str, Any]] = []
        self.audited: list[dict[str, Any]] = []

    def call(self, stage: str, **kw: Any) -> SimpleNamespace:
        if stage == "audit":
            self.audited.append(kw)
            return SimpleNamespace(text=self.audits.pop(0) if self.audits else PASS, stop_reason="end_turn")
        self.sent.append({"stage": stage, **kw})
        a = self.answers.pop(0) if self.answers else "RESPONSE TO SPECIAL INTERROGATORY NO. 1:\n\nWords."
        text, stop = a if isinstance(a, tuple) else (a, "end_turn")  # (text, stop_reason) scripts a cut answer
        return SimpleNamespace(text=text, stop_reason=stop)


def _limits(cap: float) -> Any:
    from jobs.limits import Limits

    return Limits(cap_usd=cap, monthly_budget_usd=1_000.0, usd_per_scanned_page=0.0, usd_per_audit_claim=0.0)


#: A cap no test run here reaches.
LIM = _limits(50.0)


def _drafter(tmp_path: Path, door: Door, cls: str = "discovery_response") -> compose.Drafter:
    firm = drafting_firm.load(make_inputs(tmp_path / "inputs"))
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    d = compose.Drafter(data, door, firm, cls, "Please answer No. 7 from the records.", ["CONTEXT"], 2, print)
    d.wording = "## THE FIRM'S RULES\n\n- [rule r1] Say Responding Party."
    return d


def _parts(n: int = 12) -> list[uw.Part]:
    out = []
    for i in range(1, n + 1):
        fixed = f"SPECIAL INTERROGATORY NO. {i}:\n\nState each provider seen for item {i}.\n\nRESPONSE TO SPECIAL INTERROGATORY NO. {i}:\n\n"
        out.append(uw.Part(str(i), fixed + f"Answer {i} as filed, with a staff edit {i * 7}.\n", fixed))
    return out


def _pack(text: str = CORPUS) -> rs.Pack:
    return rs.Pack("=== FILE: clinic.pdf (folder /Medical) ===\n[p.1]\n" + text + "\n", cap=500_000, pages_read=1)


def _sent_text(door: Door) -> str:
    return "\n".join(str(s["system"]) + json.dumps(s["messages"]) for s in door.sent)


# ---- 1. one touched unit of twelve --------------------------------------------------------------


def test_one_touched_unit_of_twelve_is_one_call_and_eleven_units_are_untouched(tmp_path):
    """MUTATION: send every unit (or write an untouched one) and the call count
    or a byte comparison fails."""
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    parts = _parts()
    got = d.write_units(parts, {"7": "Answer from the records."}, {"7": _pack()}, CORPUS, limits=LIM)
    assert got.calls == 2 and len(door.sent) == 1 and door.sent[0]["stage"] == "compose"
    assert len(door.audited) == 1 and got.written == ["7"] and got.held == {}
    for p in parts:
        if p.id != "7":
            assert got.texts[p.id] == p.text  # byte for byte
            assert f"Answer {p.id} as filed" not in _sent_text(door)  # never sent
            assert f"Answer {p.id} as filed" not in json.dumps(door.audited)
    seven = parts[6]
    assert got.texts["7"] == seven.fixed + GOOD + "\n"  # the fixed opening carried, the old spacing kept
    assert list(got.texts) == [p.id for p in parts]


def test_the_writer_gets_the_first_drafts_system_block_and_rules(tmp_path):
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    d.write_units(_parts(), {"7": "Answer from the records."}, {"7": _pack()}, CORPUS, limits=LIM)
    sent = door.sent[0]
    assert sent["system"] == d.compose_system() and "[rule r1] Say Responding Party." in sent["system"]
    user = sent["messages"][0]["content"]
    assert user.startswith(d.context) and "THE RECORD DIGEST (every fact you use must trace" in user
    assert "Answer 7 as filed" in user and "Answer from the records." in user


def test_a_resumed_write_reads_its_saved_answer_and_pays_nothing(tmp_path):
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    args = (_parts(), {"7": "Answer from the records."}, {"7": _pack()}, CORPUS)
    first = d.write_units(*args, limits=LIM)
    again = d.write_units(*args, limits=LIM)
    assert (first.calls, again.calls, len(door.sent), len(door.audited)) == (2, 0, 1, 1)
    assert again.texts == first.texts


# ---- 2. the check, one repair, then a hold ----------------------------------------------------------


def test_words_failing_the_check_get_one_repair_then_hold_check_failed(tmp_path):
    """MUTATION: a second repair, or filing the refused words, fails this."""
    door = Door([BAD, BAD])
    d = _drafter(tmp_path, door)
    parts = _parts()
    got = d.write_units(parts, {"3": "Make it say she stayed overnight."}, {"3": _pack()}, CORPUS, limits=LIM)
    assert [s["stage"] for s in door.sent] == ["compose", "repair"] and got.calls == 2
    assert got.held == {"3": uw.CHECK_FAILED} and uw.CHECK_FAILED in uw.HOLDS
    assert got.texts["3"] == parts[2].text and got.written == []
    assert any("quotation not found verbatim" in f for f in got.findings["3"])
    repair = door.sent[1]["messages"][0]["content"]
    assert "UNIT REPAIR" in repair and BAD in repair
    rec = json.loads((d.data / uw.record_name({"3": "Make it say she stayed overnight."})).read_text(encoding="utf-8"))
    assert rec["held"] == {"3": "check_failed"} and rec["calls"] == 2


def test_the_writers_holds_are_reasons_of_the_one_hold():
    """check_failed is the fifth reason on the same hold, routed like the other four."""
    assert uw.HOLD_REASONS == ("region_change", "structure_change", "unread", "over_cap", "check_failed")
    assert set(uw.HOLDS) <= set(uw.HOLD_REASONS)


def test_a_repair_that_passes_is_placed(tmp_path):
    door = Door([BAD, GOOD])
    d = _drafter(tmp_path, door)
    got = d.write_units(_parts(), {"3": "Answer from the records."}, {"3": _pack()}, CORPUS, limits=LIM)
    assert got.calls == 3 and got.written == ["3"] and got.texts["3"].endswith(GOOD + "\n")
    assert len(door.audited) == 1  # the refused words never reach the audit


def test_words_that_restate_an_opening_are_refused(tmp_path):
    """The restated request is code's: the writer may not write it, nor another unit."""
    parts = _parts(3)
    d = _drafter(tmp_path, Door())
    own = "SPECIAL INTERROGATORY NO. 2:\n\n" + GOOD
    other = GOOD + "\n\nRESPONSE TO SPECIAL INTERROGATORY NO. 3:"
    assert uw.check(d, parts[1], own, CORPUS, parts)
    assert uw.check(d, parts[1], other, CORPUS, parts)
    assert uw.check(d, parts[1], GOOD, CORPUS, parts) == []
    assert uw.check(d, parts[1], "  ", CORPUS, parts) == ["the unit's new words are empty"]


def test_a_label_inside_a_longer_label_is_not_an_opening_written_in(tmp_path):
    """Where labels carry no colon, No. 1's sits inside No. 12's: a head counts only where it opens a
    line and ends at a boundary. MUTATION: drop the boundary and No. 1's own label matches No. 12's."""
    d = _drafter(tmp_path, Door())
    one = uw.Part("1", "REQUEST FOR ADMISSION NO. 1\n\nAdmit.\n", "REQUEST FOR ADMISSION NO. 1\n\n")
    twelve = uw.Part("12", "REQUEST FOR ADMISSION NO. 12\n\nAdmit.\n", "REQUEST FOR ADMISSION NO. 12\n\n")
    assert uw.check(d, one, "Denied, as in the answer to REQUEST FOR ADMISSION NO. 12.", CORPUS, [one, twelve]) == []
    assert uw.check(d, one, "Denied.\nREQUEST FOR ADMISSION NO. 12 is answered apart.", CORPUS, [one]) == []
    assert uw.check(d, one, "Denied.\nREQUEST FOR ADMISSION NO. 12\nAdmit.", CORPUS, [one, twelve])


def test_a_heading_restated_on_the_answers_own_line_is_refused(tmp_path):
    """MUTATION: match only whole lines and a heading with the answer after it on one line passes."""
    parts = _parts(3)
    d = _drafter(tmp_path, Door())
    words = "RESPONSE TO SPECIAL INTERROGATORY NO. 3: " + GOOD
    assert uw.check(d, parts[1], words, CORPUS, parts)


# ---- 3. a first draft sends what it sent before -------------------------------------------------------


def _first_draft(d: compose.Drafter, door: Door) -> str:
    d.compose("## DIGEST\n\n[p.1] A visit.")
    d.repair_format("# DOC\n\nBody.", ["missing the court line"])
    return hashlib.sha256(json.dumps(door.sent, sort_keys=True).encode()).hexdigest()


def test_a_first_draft_sends_the_same_request_bytes(tmp_path):
    door = Door()
    firm = drafting_firm.load(make_inputs(tmp_path / "inputs"))
    (tmp_path / "data").mkdir()
    d = compose.Drafter(tmp_path / "data", door, firm, "discovery_response", "Please respond to the set.",
                        ["CONTEXT ONE"], 2, lambda m: None)  # fmt: skip
    d.wording = "## THE FIRM'S RULES\n\n- Rule one."
    assert _first_draft(d, door) == FIRST_DRAFT_REQUESTS


def test_finish_writer_builds_the_drafter_a_first_draft_always_had(tmp_path, monkeypatch):
    """``Finish._drafter`` now builds through ``finish.writer``: same skeleton,
    doorway tag, context and attached rules as before. MUTATION: drop the
    ``firm_wording.attach`` call and the rules marker is missing."""
    from jobs import firm_wording

    monkeypatch.setattr(firm_wording, "block_for", lambda data, st=None: f"## RULES-MARKER for {st}")
    door = Door()
    firm = drafting_firm.load(make_inputs(tmp_path / "inputs"))
    data = tmp_path / "data"
    data.mkdir()
    job = SimpleNamespace(request_text="Please respond to the set.")
    run = SimpleNamespace(data=data, doorway=door, firm=firm, cls="discovery_response", job=job, log=print)
    d = finish.writer(run, data / "set-1", "set-1", "special_interrogatories", ["CONTEXT ONE"], 2)
    assert isinstance(d.doorway, finish.SetDoorway) and d.wording == "## RULES-MARKER for special_interrogatories"
    assert "## RULES-MARKER for special_interrogatories" in d.compose_system()
    assert d.skeleton() == firm.skeleton("discovery_response") and d.context.endswith("CONTEXT ONE")
    plain = finish.writer(run, data, "", None, ["CONTEXT ONE"], 2)
    assert plain.doorway is door
    (data / "set-1").mkdir()
    d.wording = "## THE FIRM'S RULES\n\n- Rule one."
    door.sent.clear()
    d.compose("## DIGEST\n\n[p.1] A visit.")
    assert door.sent[0]["custom_id"].startswith("set-1-compose-")


# ---- 4. no records in scope, over the cap ---------------------------------------------------------------


def _corpus(tmp_path: Path, files: list[tuple[str, str, str, list[str]]]) -> Path:
    data = tmp_path / "data"
    (data / "text").mkdir(parents=True, exist_ok=True)
    rows = []
    for fid, name, folder, pages in files:
        p = data / "text" / f"{fid}.txt"
        p.write_text("".join(f"[p.{i}]\n{t}\n" for i, t in enumerate(pages, 1)), encoding="utf-8")
        rows.append({"id": fid, "name": name, "folder": folder, "ext": ".pdf", "pages": len(pages),
                     "transcribe": [], "text_path": str(p), "chars": 0, "source_path": str(p)})  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    return data


def test_a_touched_unit_with_no_records_in_scope_holds_unread_and_is_never_sent(tmp_path):
    """MUTATION: call the writer on an empty pack and it writes from nothing."""
    data = _corpus(tmp_path, [("x", "IMG_0001.jpg", "/Scene", ["a photograph"])])
    rs.scope(data, None, [{"key": "", "variant": "special_interrogatories"}])
    parts = _parts()
    pack = rs.touched_pack(data, "special_interrogatories", parts[6].text, "Answer from the records.")
    assert rs.hold_reason(pack) == "unread"
    door = Door([GOOD])
    got = _drafter(tmp_path, door).write_units(
        parts, {"7": "Answer from the records."}, {"7": pack}, CORPUS, limits=LIM
    )
    assert got.held == {"7": "unread"} and got.calls == 0 and door.sent == [] and got.texts["7"] == parts[6].text


def test_a_touched_unit_whose_records_are_all_over_its_cap_holds_over_cap(tmp_path, monkeypatch):
    data = _corpus(tmp_path, [("m", "ER record.pdf", "/Medical", ["Seen for neck pain at the clinic."])])
    rs.scope(data, None, [{"key": "", "variant": "special_interrogatories"}])
    monkeypatch.setitem(rs.CAPS, "special_interrogatories", 10)
    pack = rs.touched_pack(data, "special_interrogatories", "neck", "Answer.")
    assert pack.text == "" and pack.pages_left_out == 1 and rs.hold_reason(pack) == "over_cap"
    door = Door()
    got = _drafter(tmp_path, door).write_units(_parts(), {"7": "Answer."}, {"7": pack}, CORPUS, limits=LIM)
    assert got.held == {"7": "over_cap"} and door.sent == []


def test_a_touched_pack_is_ranked_by_the_units_words_and_reads_the_records(tmp_path):
    data = _corpus(tmp_path, [("m", "ER record.pdf", "/Medical", ["Seen for neck pain at the clinic."])])
    rs.scope(data, None, [{"key": "", "variant": "special_interrogatories"}])
    pack = rs.touched_pack(data, "special_interrogatories", "State each provider.", "Add the clinic visit.")
    assert "neck pain" in pack.text and pack.pages_read == 1 and rs.hold_reason(pack) is None
    assert rs.unit_terms("SPECIAL INTERROGATORY: Identify the Exampletown clinic visit") == ["exampletown", "clinic"]


def test_a_production_unit_reads_the_inventory_and_an_empty_file_holds(tmp_path):
    data = _corpus(tmp_path, [("m", "ER record.pdf", "/Medical", ["Seen."])])
    rs.scope(data, None, [{"key": "", "variant": "requests_for_production"}])
    pack = rs.touched_pack(data, "requests_for_production", "x", "y")
    assert "| ER record.pdf |" in pack.text and rs.hold_reason(pack) is None
    (data / "scope.json").write_text(json.dumps({"files": []}), encoding="utf-8")
    assert rs.hold_reason(rs.touched_pack(data, "requests_for_production", "x", "y")) == "unread"


def test_the_job_limits_are_required(tmp_path):
    """MUTATION: give ``limits`` a default and a caller that forgets it writes unpriced."""
    with pytest.raises(TypeError, match="limits"):
        _drafter(tmp_path, Door()).write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS)  # type: ignore[call-arg]


def test_a_run_priced_over_the_cap_holds_every_touched_unit_and_spends_nothing(tmp_path):
    door = Door([GOOD, GOOD])
    d = _drafter(tmp_path, door)
    touched = {"2": "Answer.", "5": "Answer."}
    recs = {"2": _pack(), "5": _pack()}
    got = d.write_units(_parts(), touched, recs, CORPUS, limits=_limits(0.4))  # under FIXED_USD alone
    assert got.held == {"2": "over_cap", "5": "over_cap"} and door.sent == [] and got.calls == 0
    assert got.limit.startswith("per_job_cap_usd") or "cap" in got.limit
    ok = d.write_units(_parts(), touched, recs, CORPUS, limits=LIM)  # two writes and their audits fit
    assert ok.written == ["2", "5"] and ok.calls == 4


def test_what_the_job_already_spent_counts_against_the_cap(tmp_path):
    """MUTATION: price without ``spent`` (or without FIXED_USD) and this run goes ahead and overspends."""
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    got = d.write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS, limits=_limits(5.0), spent=lambda: 4.9)
    assert got.held == {"2": "over_cap"} and door.sent == []


def test_the_price_carries_the_change_lanes_fixed_allowance(tmp_path):
    """MUTATION: price the characters alone and a cap between them and FIXED_USD on top lets the run spend."""
    from jobs.drafting.revise.run import FIXED_USD

    d = _drafter(tmp_path, Door([GOOD]))
    a = uw.Ask(_parts()[1], "Answer.", _pack().text)
    chars = uw._unsaved_chars(d, a, (CORPUS, _parts()), int(uw.UNIT_OUTPUT_TOKENS * uw.OUT_CHARS_PER_TOKEN))
    usd = chars / 1_000_000 * float(d.firm.data["budget"]["usd_per_million_chars"])
    got = d.write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS, limits=_limits(usd + FIXED_USD / 2))
    assert got.held == {"2": "over_cap"} and got.calls == 0


def _full_price_chars(d: compose.Drafter, a: uw.Ask, ceiling: int) -> int:
    """A unit's worst case counted here, apart from the code: the write and its audit, then a repair
    carrying the refused answer at its ceiling and a findings list quoting it, and its audit."""
    user = len(uw.write_user(d, a))
    repair = len(uw.repair_system(d)) + user + len(uw.UNIT_REPAIR) + ceiling + ceiling + uw.FINDINGS_CHARS
    one_audit = len(uw.audit_system(d, a)) + len(uw.audit_user(a, "")) + ceiling
    one_audit += int(uw.audit_max(d) * uw.OUT_CHARS_PER_TOKEN)
    return len(d.compose_system()) + user + repair + 2 * one_audit


def _priced_between(tmp_path: Path, short_by: int) -> Any:
    """A run whose cap sits ``short_by / 2`` characters under the full worst case."""
    from jobs.drafting.revise.run import FIXED_USD

    d = _drafter(tmp_path, Door([GOOD]))
    a = uw.Ask(_parts()[1], "Answer.", _pack().text)
    ceiling = int(uw.UNIT_OUTPUT_TOKENS * uw.OUT_CHARS_PER_TOKEN)
    full = _full_price_chars(d, a, ceiling)
    assert uw._unsaved_chars(d, a, (CORPUS, _parts()), ceiling) == full
    cap = FIXED_USD + (full - short_by / 2) / 1_000_000 * float(d.firm.data["budget"]["usd_per_million_chars"])
    return d.write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS, limits=_limits(cap))


def test_a_change_that_reserved_the_fixed_allowance_is_not_charged_it_twice(tmp_path):
    """The run's fixed allowance is counted once: a change job whose own ``_project`` reserved it
    passes 0.0. MUTATION: ignore ``fixed_usd`` and the run that fits is held."""
    d = _drafter(tmp_path, Door([GOOD]))
    a = uw.Ask(_parts()[1], "Answer.", _pack().text)
    chars = _full_price_chars(d, a, int(uw.UNIT_OUTPUT_TOKENS * uw.OUT_CHARS_PER_TOKEN))
    cap = 1.0 + chars / 1_000_000 * float(d.firm.data["budget"]["usd_per_million_chars"]) + 0.01
    args = (_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS)
    held = d.write_units(*args, limits=_limits(cap), spent=lambda: 1.0)
    assert held.held == {"2": "over_cap"} and held.calls == 0
    ran = d.write_units(*args, limits=_limits(cap), spent=lambda: 1.0, fixed_usd=0.0)
    assert ran.written == ["2"] and ran.calls == 2


def test_the_price_allows_for_the_repairs_findings_list(tmp_path):
    """MUTATION: leave the findings list out of the repair's price and this run fits under the cap."""
    ceiling = int(uw.UNIT_OUTPUT_TOKENS * uw.OUT_CHARS_PER_TOKEN)
    assert _priced_between(tmp_path, ceiling + uw.FINDINGS_CHARS).held == {"2": "over_cap"}


def test_the_price_allows_a_repair_carrying_a_refused_answer_at_its_ceiling(tmp_path):
    """MUTATION: leave the refused answer out of the repair's price and this run fits under the cap."""
    ceiling = int(uw.UNIT_OUTPUT_TOKENS * uw.OUT_CHARS_PER_TOKEN)
    assert _priced_between(tmp_path, ceiling).held == {"2": "over_cap"}


def test_a_resume_does_not_price_units_already_written(tmp_path):
    """MUTATION: price saved units again and a resume under a tighter cap holds paid, passing words."""
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    args = (_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS)
    assert d.write_units(*args, limits=_limits(5.0)).written == ["2"]
    again = d.write_units(*args, limits=_limits(5.0), spent=lambda: 4.99)
    assert again.written == ["2"] and again.held == {} and again.calls == 0 and len(door.sent) == 1


def test_an_answer_cut_at_its_ceiling_is_refused_never_continued(tmp_path):
    """One call is one call: MUTATION: continue a cut answer and the sent count and ``calls`` disagree."""
    door = Door([(GOOD, "max_tokens"), GOOD])
    d = _drafter(tmp_path, door)
    got = d.write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS, limits=LIM)
    assert [s["stage"] for s in door.sent] == ["compose", "repair"] and got.calls == 3
    assert len(door.audited) == 1  # the cut answer is refused before the audit; the repair is audited
    assert door.sent[0]["max_tokens"] <= uw.UNIT_OUTPUT_TOKENS and got.written == ["2"]
    assert uw.CEILING in door.sent[1]["messages"][0]["content"]


def test_each_change_keeps_its_own_record(tmp_path):
    """MUTATION: one fixed record file and the second change overwrites the first's."""
    d = _drafter(tmp_path, Door([GOOD, "Denied."]))
    d.write_units(_parts(), {"2": "Answer."}, {"2": _pack()}, CORPUS, limits=LIM)
    d.write_units(_parts(), {"4": "Deny it."}, {"4": None}, CORPUS, limits=LIM)
    one = json.loads((d.data / uw.record_name({"2": "Answer."})).read_text(encoding="utf-8"))
    two = json.loads((d.data / uw.record_name({"4": "Deny it."})).read_text(encoding="utf-8"))
    assert (one["written"], two["written"]) == (["2"], ["4"])


def test_a_blank_answer_is_filled_and_keeps_what_separates_it_from_the_next_unit():
    """MUTATION: drop the blank body's whitespace and No. 8's label glues onto the answer."""
    head = "RESPONSE TO SPECIAL INTERROGATORY NO. 7:"
    nxt = "SPECIAL INTERROGATORY NO. 8:\n\nState the date.\n"
    bare = uw.Part("7", head + "\n\n", head)
    assert uw.place(bare, "Denied.") + nxt == head + "\n\nDenied.\n\n" + nxt
    spaced = uw.Part("7", head + "\n\n", head + "\n\n")  # the unit is all opening: nothing after it
    assert uw.place(spaced, "Denied.") + nxt == head + "\n\nDenied.\n\n" + nxt
    trailing = uw.Part("7", head + "\n\n\n", head + "\n\n")
    assert uw.place(trailing, "Denied.") == head + "\n\nDenied.\n"


def test_an_instruction_needing_no_records_is_written_without_a_digest(tmp_path):
    door = Door(["Denied."])
    got = _drafter(tmp_path, door).write_units(
        _parts(), {"4": "Make it a plain denial."}, {"4": None}, CORPUS, limits=LIM
    )
    assert got.written == ["4"] and uw.NO_RECORDS in door.sent[0]["messages"][0]["content"]


def test_a_touched_id_the_document_lacks_or_with_no_records_entry_is_refused(tmp_path):
    d = _drafter(tmp_path, Door())
    with pytest.raises(ValueError, match="does not have"):
        d.write_units(_parts(), {"200": "x"}, {"200": None}, CORPUS, limits=LIM)
    with pytest.raises(ValueError, match="no instruction"):
        d.write_units(_parts(), {"2": "  "}, {"2": None}, CORPUS, limits=LIM)
    with pytest.raises(ValueError, match="no records entry"):
        d.write_units(_parts(), {"2": "x"}, {}, CORPUS, limits=LIM)
    with pytest.raises(ValueError, match="fixed opening"):
        uw.Part("1", "body", "HEAD")


# ---- 5. the model audit -------------------------------------------------------------------------------


def test_words_the_audit_refuses_get_one_repair_audited_again_then_hold(tmp_path):
    """MUTATION: skip the audit, or file the words it refused, and the unit is written."""
    door = Door([GOOD, GOOD + " Again."], audits=[finding("a stay overnight"), finding("a stay overnight")])
    d = _drafter(tmp_path, door)
    got = d.write_units(_parts(), {"3": "Answer from the records."}, {"3": _pack()}, CORPUS, limits=LIM)
    assert [s["stage"] for s in door.sent] == ["compose", "repair"] and len(door.audited) == 2
    assert got.held == {"3": uw.CHECK_FAILED} and got.calls == 4 and got.written == []
    assert any("INVENTED" in f for f in got.findings["3"])
    assert "a stay overnight" in door.sent[1]["messages"][0]["content"]  # the repair is told why


def test_the_audit_reads_the_units_own_records_with_the_first_drafts_system_block(tmp_path):
    """MUTATION: audit against nothing (or the first draft's whole digest) and the pack is missing."""
    door = Door([GOOD])
    d = _drafter(tmp_path, door)
    d.write_units(_parts(), {"7": "Answer from the records."}, {"7": _pack()}, CORPUS, limits=LIM)
    sent = door.audited[0]
    assert sent["system"] == d.audit_system(_pack().text) and CORPUS in sent["system"]
    assert GOOD in sent["messages"][0]["content"]


def test_an_audit_that_does_not_finish_is_a_finding(tmp_path):
    """MUTATION: read a tally-less audit as a pass and the unit is written."""
    door = Door([GOOD, GOOD + " Again."], audits=["| a row |", "| a row |"])
    got = _drafter(tmp_path, door).write_units(_parts(), {"3": "Answer."}, {"3": _pack()}, CORPUS, limits=LIM)
    assert got.held == {"3": uw.CHECK_FAILED} and uw.AUDIT_UNFINISHED in got.findings["3"]

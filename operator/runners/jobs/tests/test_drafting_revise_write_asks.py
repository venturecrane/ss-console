"""One path, step 3b: a change asking for an answer written or rewritten from
the matter's records is written by the first draft's writer
(``revise/write_asks.py``, ``unit_writer``), in the filed file, every other
part carried as filed; the instruction reader no longer lets the model name an
action or a phrase-book key (``instructions._decide``).

Driven through the real ``ReviseSetRun`` with the firm-rules stage stood in for
(``test_drafting_revise_book``). Every name, number and sentence is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
import test_drafting_revise_book as tb
from demand_testkit import MATTER
from test_drafting_revise_book import _SEATS, PRIVACY, _run, _sent, _track, stage, world  # noqa: F401 - stage and world are pytest fixtures the tests request by name
from test_drafting_revise_onepath import PROD, _answer, _parts_changed, _render, _seat, _swap_in, _twenty
from test_drafting_revise_set import NAMES, SetSeat, response_doc, text_of

from jobs.drafting import response_scope as rs, unit_writer as uw
from jobs.drafting.revise import instructions as ins, write_asks as wa
from jobs.drafting.rulebook.types import Applied, StageResult

PRIOR = "01JAAAAAAAAAAAAAAAAAAAAAAA"  # the delivering job of ``test_drafting_revise_set._units``
SEVEN = "Responding party will produce the intake form from the Exampletown Clinic visit."
#: A 40+ character quotation no record holds: the first draft's own check refuses it.
BAD = 'Responding party states "the clinic kept her overnight for observation and scans" as recorded.'


#: An audit that finds nothing (the closing tally the first draft's audit ends on).
PASS = "No findings.\n\nSUPPORTED=1 DRIFTS=0 INVENTED=0 ARITHMETIC=0"


def finding(claim: str, verdict: str = "INVENTED") -> str:
    return f"| {claim} | {verdict} | invented reason |\n\nSUPPORTED=0 DRIFTS=0 INVENTED=1 ARITHMETIC=0"


class WriteClient:
    """The doorway's client: the instruction read answers ``items``, each
    writer call the next of ``writes``, each audit the next of ``audits``
    (else a pass), all streamed as the writer asks."""

    def __init__(self, items: list[dict], writes: list[str], audits: list[str] | None = None) -> None:
        self.items, self.writes, self.audits = items, list(writes), list(audits or [])
        self.calls: list[str] = []
        self.written: list[str] = []
        self.audited: list[str] = []
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

    @staticmethod
    def _reply(text: str) -> Any:
        usage = SimpleNamespace(input_tokens=500, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage)

    def _create(self, **params: Any) -> Any:
        user = params["messages"][-1]["content"]
        user = user if isinstance(user, str) else user[0]["text"]
        assert "THE ATTORNEY'S EMAIL" in user, "only the instruction read is not streamed"
        self.calls.append(user)
        return self._reply(json.dumps({"items": self.items}))

    def _stream(self, **params: Any) -> Any:
        user = params["messages"][-1]["content"]
        user = user if isinstance(user, str) else user[0]["text"]
        self.calls.append(user)
        if user.startswith(uw.AUDIT_HEAD):
            self.audited.append(params["system"] if isinstance(params["system"], str) else str(params["system"]))
            reply = self._reply(self.audits.pop(0) if self.audits else PASS)
        else:
            self.written.append(user)
            reply = self._reply(self.writes.pop(0))

        class St:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def get_final_message(self):
                return reply

        return St()


@pytest.fixture
def client(monkeypatch):
    made: dict[str, WriteClient] = {}

    def factory(items, writes=(), audits=()):
        made["c"] = WriteClient(list(items), list(writes), list(audits))
        return made["c"]

    holder = SimpleNamespace(writes=[], audits=[])
    monkeypatch.setattr(tb, "Client", lambda items: factory(items, holder.writes, holder.audits))
    return holder


def _records(world: Path, files: list[tuple[str, str, str, list[str]]], variant: str = "requests_for_production",
             matter: str = MATTER) -> Path:  # fmt: skip
    """The delivering job's data dir: its extracted text and scope, as a first draft leaves them."""
    data = world / "jobs" / PRIOR / "data"
    (data / "text").mkdir(parents=True, exist_ok=True)
    (data.parent / "job.json").write_text(json.dumps({"matter_id": matter}), encoding="utf-8")
    rows = []
    for fid, name, folder, pages in files:
        p = data / "text" / f"{fid}.txt"
        p.write_text("".join(f"[p.{i}]\n{t}\n" for i, t in enumerate(pages, 1)), encoding="utf-8")
        rows.append({"id": fid, "name": name, "folder": folder, "ext": ".pdf", "pages": len(pages),
                     "transcribe": [], "text_path": str(p), "chars": 0, "source_path": str(p)})  # fmt: skip
    (data / "extracted.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    rs.scope(data, None, [{"key": "", "variant": variant}])
    return data


CLINIC = [("m", "Exampletown Clinic intake.pdf", "/Medical", ["Intake at Exampletown Clinic for neck pain."])]


def _item(quote: str, numbers: list[str], **kw: Any) -> dict:
    return {"quote": quote, "numbers": numbers, "set_type": "", "mode": "add", "part": "answer",
            "needs_records": False, "grounds": [], **kw}  # fmt: skip


# ---- what a change now gets -------------------------------------------------------------------
def test_fill_in_no_7_from_the_records_is_written_by_code_and_the_other_19_are_carried(world, stage, client) -> None:
    """FALSIFIER: keep the change ``other`` (today) and it ends left for SMD;
    send every response and the writer's call carries No. 8's words."""
    _records(world, CLINIC)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"{_answer(7)} {SEVEN}"]
    v, c, jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {"7"}
    assert f"{_answer(7)} {SEVEN}" in text_of(_sent(world, "file-rfp"))
    assert len(c.written) == 1 and "Exampletown Clinic intake.pdf" in c.written[0]
    assert _answer(8) not in c.written[0] and _answer(6) not in c.written[0]  # never sent
    assert _render(jd)["asks"] == {"7": ["answer_from_records"]}
    assert (jd / "data" / "units" / "00" / "records" / "scope.json").is_file()


def test_make_no_3_a_plain_denial_is_rewritten_by_code_with_no_records(world, stage, client) -> None:
    """A rewrite that needs no records is made with no delivering job on the
    seat at all. FALSIFIER: read records for every write and this holds unread."""
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = ["Denied."]
    item = _item(email[:-1], ["3"], mode="replace")
    v, c, jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "delivered", v.reason
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {"3"}
    out = text_of(_sent(world, "file-rfp"))
    assert "Denied." in out and _answer(3) not in out and _answer(4) in out
    assert len(c.written) == 1 and _render(jd)["asks"] == {"3": ["rewrite_answer"]}


def _two_kinds() -> SetSeat:
    return SetSeat({f"file-{k}": (NAMES[k], response_doc(k)) for k in ("special", "rfp")})


def test_one_answerable_and_one_unreadable_response_holds_unread_and_files_and_pays_nothing(
    world, stage, client
) -> None:
    """The production response reads the file inventory; the special
    interrogatory's set type reads nothing in scope (a photograph). Neither is
    written. FALSIFIER: check records per document as it renders and the
    production answer is written and paid for before the hold."""
    _records(world, [("x", "IMG_0001.jpg", "/Scene", ["a photograph"])], "special_interrogatories")
    email = (
        "For RFP No. 2 fill in the answer from the records. For special rog No. 1 fill in the answer from the records."
    )
    items = [
        _item("For RFP No. 2 fill in the answer from the records", ["2"], needs_records=True),
        _item("For special rog No. 1 fill in the answer from the records", ["1"], needs_records=True),
    ]
    client.writes = ["Never asked."]
    v, c, _jd = _run(world, _two_kinds(), items, request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert v.reason.endswith("nothing was filed") and "photograph" not in v.reason
    assert c.written == [] and stage.seen == [] and _SEATS["seat"].sent == []


def test_records_the_delivering_job_no_longer_has_and_the_file_cannot_be_read_again_hold_unread(
    world, stage, client, monkeypatch
) -> None:
    """Only when both reads fail. FALSIFIER: hold on the copy's absence alone
    and ``read_file`` is never asked."""
    asked: list[Path] = []

    def fails(run, d):
        asked.append(d)
        raise OSError("the seat lists no files")

    monkeypatch.setattr(wa, "read_file", fails)
    email = "For RFP No. 7 fill in the answer from the records."
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert c.written == [] and _SEATS["seat"].sent == [] and len(asked) == 1


def test_records_wiped_after_delivery_are_read_again_from_the_matter_file(world, stage, client, monkeypatch) -> None:
    """The delivering job's dir is gone (wiped 72h after delivery); the matter's
    file is read again the way the first draft read it, and the answer is
    written. FALSIFIER: hold whenever the copy is gone and this holds unread."""

    def reads(run, d):  # the pull and the text layer, as ``demand.preflight`` leaves them
        (d / "text").mkdir(parents=True, exist_ok=True)
        p = d / "text" / "m.txt"
        p.write_text("[p.1]\nIntake at Exampletown Clinic for neck pain.\n", encoding="utf-8")
        row = {"id": "m", "name": "Exampletown Clinic intake.pdf", "folder": "/Medical", "ext": ".pdf", "pages": 1,
               "transcribe": [], "text_path": str(p), "chars": 0, "source_path": str(p)}  # fmt: skip
        (d / "extracted.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")

    monkeypatch.setattr(wa, "read_file", reads)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"{_answer(7)} {SEVEN}"]
    v, c, jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    assert "Exampletown Clinic intake.pdf" in c.written[0]
    assert (jd / "data" / "units" / "00" / "records" / "scope.json").is_file()


def test_copied_records_read_their_own_text_never_the_delivering_jobs_dir(tmp_path) -> None:
    """FALSIFIER: copy extracted.jsonl as it is and its rows point into the
    delivering job's dir, which is wiped while the change is still open."""
    data = _records(tmp_path, CLINIC, "special_interrogatories")
    rdir = tmp_path / "unit" / "records"
    wa._copy(data, rdir)
    rows = [json.loads(x) for x in (rdir / "extracted.jsonl").read_text(encoding="utf-8").splitlines() if x]
    assert rows and all(Path(r["text_path"]).parent == rdir / "text" for r in rows)
    assert all(Path(r["text_path"]).is_file() and str(data) not in r["text_path"] for r in rows)
    assert (rdir / "scope.json").read_text(encoding="utf-8") == (data / "scope.json").read_text(encoding="utf-8")


def test_apply_all_firm_rules_goes_through_the_rule_stage_and_never_the_writer(world, stage, client) -> None:
    """An empty instruction list ("apply all firm rules"): step 2's whole-document
    rule path, as on the branch before 3b. FALSIFIER: send a read with no
    instructions to the writer and it is called."""
    stage.plans[PROD] = _swap_in([3, 4], "rule:wr-plain")
    v, c, _jd = _run(world, _seat(), [])
    assert v.outcome == "delivered", v.reason
    assert stage.seen and c.written == []
    assert _parts_changed(_twenty(), _sent(world, "file-rfp")) == {"3", "4"}


def test_a_write_over_the_jobs_cap_holds_over_cap_and_the_writer_calls_nothing(
    world, stage, client, monkeypatch
) -> None:
    """FALSIFIER: price the writer with nothing (or the fixed allowance twice
    where it fits) and it writes past the cap."""
    _records(world, CLINIC)
    monkeypatch.setattr(uw, "UNIT_OUTPUT_TOKENS", 10**9)  # its worst case far past the change cap
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = ["Never asked."]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: over_cap:"), v.reason
    assert c.written == [] and _SEATS["seat"].sent == []


def test_a_write_failing_its_check_twice_holds_check_failed(world, stage, client) -> None:
    """FALSIFIER: file the second answer unchecked and a quotation no record holds is filed."""
    _records(world, CLINIC)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [BAD, BAD]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert len(c.written) == 2 and _SEATS["seat"].sent == [] and "overnight" not in v.reason


def test_an_added_answer_that_drops_a_sentence_holds_check_failed(world, stage, client) -> None:
    """``answer_from_records`` only adds. FALSIFIER: drop the keep check and
    the filed answer loses its own sentence."""
    _records(world, CLINIC)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [SEVEN]
    v, _c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert _SEATS["seat"].sent == []


def test_an_attorney_marker_is_filled_not_kept(world, stage, client) -> None:
    _records(world, CLINIC)
    blob = _twenty({7: "{{ATTORNEY: answer from the clinic records}} Responding party answers item 7."})
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"Responding party answers item 7. {SEVEN}"]
    v, _c, _jd = _run(world, _seat(blob), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    assert _parts_changed(blob, _sent(world, "file-rfp")) == {"7"}
    assert not any("{{ATTORNEY" in p for p in text_of(_sent(world, "file-rfp")))


# ---- the act and the keys are code's ---------------------------------------------------------
BOOK = SimpleNamespace(entries={
    "privacy": SimpleNamespace(key="privacy", kind="objection", names=("privacy",)),
    "no_docs": SimpleNamespace(key="no_docs", kind="disposition", names=("no documents",)),
})  # fmt: skip


@pytest.mark.parametrize(
    "quote, kw, want",
    [
        ("For No. 9 add a privacy objection", {"part": "objections"}, ("add_objection", ("privacy",))),
        ("For No. 9 take out the privacy objection", {"mode": "remove", "part": "objections"},
         ("remove_objection", ("privacy",))),
        ("For No. 9 use the no documents phrase", {"mode": "replace"}, ("use_phrase", ("no_docs",))),
        ("For No. 9 strike the last sentence", {"mode": "remove"}, ("remove_sentence", ())),
        ("For No. 9 the client had no coverage", {"text": "Responding party had no coverage."}, ("add_fact", ())),
        ("Fill in No. 9 from the records", {"needs_records": True}, ("answer_from_records", (ins.RECORDS,))),
        ("Fill in No. 9", {}, ("answer_from_records", (ins.RECORDS,))),
        ("Make No. 9 a plain denial", {"mode": "replace"}, ("rewrite_answer", ())),
        ("No. 9 should say no documents, from the records", {"mode": "replace", "needs_records": True},
         ("rewrite_answer", (ins.RECORDS,))),
        ("Put No. 9 in a table", {"mode": "other"}, ("other", ())),
    ],
)  # fmt: skip
def test_code_decides_the_act_and_the_firms_entry_from_his_quote(quote, kw, want) -> None:
    """FALSIFIER: take an act or a key from the model and these depend on its guess."""
    act, keys, _grounds, why = ins._decide(_item(quote, ["9"], **kw), quote, BOOK)
    assert why == "" and (act, keys) == want


def test_the_model_is_never_asked_for_an_action_or_a_key() -> None:
    assert '"action"' not in ins.SYSTEM and '"keys"' not in ins.SYSTEM
    assert '"mode"' in ins.SYSTEM and '"part"' in ins.SYSTEM and '"needs_records"' in ins.SYSTEM
    user = ins.user("For No. 1 add a privacy objection.", [ins.Doc("00", "requests_for_production", ("1",))], BOOK)
    assert "privacy" in user and "no_docs" not in user  # its short names, never a key to answer with


def test_the_change_job_prices_the_writer_with_its_own_limits_and_no_second_fixed_allowance(
    world, stage, client, monkeypatch
) -> None:
    """The change job's ``_project`` reserved ``FIXED_USD`` already.
    FALSIFIER: let the writer add it again (``fixed_usd=None``) and a change
    near the cap holds over_cap for money it never spends."""
    _records(world, CLINIC)
    seen: dict[str, Any] = {}
    real = uw.write

    def spy(dr, parts, touched, records, corpus_text, limits, spent=lambda: 0.0, fixed_usd=None):
        seen.update(fixed_usd=fixed_usd, cap=limits.cap_usd, spent=spent())
        return real(dr, parts, touched, records, corpus_text, limits, spent, fixed_usd)

    monkeypatch.setattr(uw, "write", spy)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"{_answer(7)} {SEVEN}"]
    v, _c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    from jobs.drafting.revise.run import REVISE_CAP_USD

    assert seen["fixed_usd"] == 0.0 and seen["cap"] <= REVISE_CAP_USD and seen["spent"] > 0  # the read was paid


# ---- the firm's own wording is no "do not" ----------------------------------------------------
NEG_BOOK = SimpleNamespace(entries={
    "never_had": SimpleNamespace(key="never_had", kind="disposition", text="Responding party never had any such documents.",
                                 names=("never had",)),
    "no_further": SimpleNamespace(key="no_further", kind="disposition", text="Responding party will not respond further.",
                                  names=("standard close",)),
    "not_calculated": SimpleNamespace(key="not_calculated", kind="objection",
                                      text="Responding party objects that the request is not reasonably calculated.",
                                      names=("not reasonably calculated",)),
    "privacy": SimpleNamespace(key="privacy", kind="objection", text="Responding party objects on privacy grounds.",
                               names=("privacy",)),
})  # fmt: skip
DOCS = [ins.Doc("00", "requests_for_production", ("5",))]


def _one(email: str, **kw: Any) -> tuple[list, str]:
    return ins._item(1, _item(email.rstrip("."), ["5"], **kw), email, DOCS, NEG_BOOK)


@pytest.mark.parametrize(
    "email, kw, act, keys",
    [
        ("For No. 5 use the never had wording.", {"mode": "replace"}, "use_phrase", ("never_had",)),
        ("For No. 5 add the never had wording.", {}, "use_phrase", ("never_had",)),  # no remove-or-add test either
        ("For No. 5 end with the standard close, it will not respond further.", {"mode": "replace"}, "use_phrase",
         ("no_further",)),
        ("For No. 5 add the not reasonably calculated objection.", {"part": "objections"}, "add_objection",
         ("not_calculated",)),
    ],
)  # fmt: skip
def test_the_firms_own_wording_made_of_never_and_not_is_not_read_as_do_not(email, kw, act, keys) -> None:
    """The shape of the three rehearsal requests held revise_unchecked before any
    change code ran. FALSIFIER: test the whole quote for "never"/"not" and each is refused."""
    got, why = _one(email, **kw)
    assert why == "" and [(i.act, i.keys) for _k, i in got] == [(act, keys)]


def test_a_real_dont_add_an_objection_is_still_refused() -> None:
    got, why = _one("For No. 5 do not add a privacy objection.", part="objections")
    assert got == [] and "says not to" in why


@pytest.mark.parametrize(
    "email",
    [
        "For No. 5 do not use the never had wording.",
        "For No. 5 don't use the never had wording.",
        "For No. 5 say no records were found instead of the never had wording.",
        "For No. 5 say no records were found rather than the never had wording.",
    ],
)
def test_his_words_not_to_use_the_firms_wording_are_refused(email) -> None:
    """Review r21: "do not use X" came out as use X. FALSIFIER: test a swap for
    no negator and each puts in the very wording he declined."""
    got, why = _one(email, mode="replace")
    assert got == [] and "not to use" in why


# ---- a write verb is written, never a swap ---------------------------------------------------
@pytest.mark.parametrize(
    "email",
    [
        "For No. 5 make the answer a plain denial, keeping the privacy objection.",
        "For No. 5 make it a plain denial rather than the never had wording.",
    ],
)
def test_a_rewrite_that_names_the_firms_wording_is_written_not_swapped(email) -> None:
    """Review r21: a replace naming an entry became that entry. FALSIFIER: swap
    on any named entry and "a plain denial" files the firm's wording instead."""
    got, why = _one(email, mode="replace")
    assert why == "" and [(i.act, i.keys) for _k, i in got] == [("rewrite_answer", ())]


def test_a_replace_naming_an_objection_entry_holds_as_before() -> None:
    """No maker removes an objection, so no swap of one is made (review r21):
    a replace of the objections is refused, as on the branch before 3b."""
    for email in ("For No. 5 use the privacy wording for the objection.", "For No. 5 add a privacy objection."):
        got, why = _one(email, mode="replace", part="objections")
        assert got == [] and "never replaced" in why
    from jobs.drafting.paper import target as tg

    assert "swap_stock_objection" not in tg.ASK_KINDS


def test_the_firms_answer_wording_swapped_in_is_held_to_the_answer_part() -> None:
    from jobs.drafting.paper import carry, target as tg

    got, why = _one("For No. 5 use the never had wording.", mode="replace")
    assert why == "" and [(i.act, i.keys) for _k, i in got] == [("use_phrase", ("never_had",))]
    kinds = tg.asks({"5": ["email"]}, [i for _k, i in got], [])
    assert kinds == {"5": ["swap_stock_phrase"]} and carry.need(set(kinds["5"])) == ("replace", "answer")


# ---- the writer sees the request; a write never drops an objection ---------------------------
def test_the_writer_is_sent_the_request_it_answers(world, stage, client) -> None:
    """Review r21: the unit carried only its heading. FALSIFIER: build the unit
    from the heading alone and the restated request is not in the prompt."""
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = ["Denied."]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "delivered", v.reason
    assert "Produce every invented record about topic 3." in c.written[0]
    assert "topic 4." not in c.written[0]
    out = text_of(_sent(world, "file-rfp"))
    assert out.count("Produce every invented record about topic 3.") == 1  # the request is carried, never written twice


OBJ = "Responding party objects that the request is vague as to time."


def test_a_rewrite_that_drops_an_objection_holds_check_failed_before_filing(world, stage, client) -> None:
    """Review r21: a rewrite dropped the objection the answer had, and failed
    late at the proof. FALSIFIER: drop ``objections_lost`` and this is caught
    only by the proof, after the writer's text is taken."""
    blob = _twenty({3: f"{OBJ} {_answer(3)}"})
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = ["Denied."]
    v, _c, _jd = _run(world, _seat(blob), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert v.stage == "revise-render" and _SEATS["seat"].sent == []


def test_a_rewrite_that_keeps_the_objection_is_filed(world, stage, client) -> None:
    blob = _twenty({3: f"{OBJ} {_answer(3)}"})
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = [f"{OBJ} Denied."]
    v, _c, _jd = _run(world, _seat(blob), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "delivered", v.reason
    assert f"{OBJ} Denied." in text_of(_sent(world, "file-rfp"))


def test_the_ledger_reads_with_the_one_objection_reader_both_ways() -> None:
    before = f"{OBJ} Without waiving that objection, none."
    assert wa.ledger(before, "Denied.") == [f"dropped: {OBJ.casefold().rstrip('.')}"]
    assert wa.ledger(before, f"{OBJ.upper()} Denied.") == []
    assert wa.ledger("Denied.", f"{OBJ} Denied.") == [f"added: {OBJ.casefold().rstrip('.')}"]
    assert wa.ledger("Without waiving that objection, none.", "Denied.") == []  # a mention, not one


# ---- review r21, second pass -----------------------------------------------------------------
def test_an_objection_added_then_rewritten_away_in_one_change_holds_check_failed(world, stage, client) -> None:
    """One response gets an objection and a rewrite; the writer answers only
    "Denied.". FALSIFIER: compare the write with the filed answer, not the one
    the objection was added to, and the new objection is dropped and filed."""
    email = "For RFP No. 4 add a privacy objection. For RFP No. 4 make the answer a plain denial."
    items = [
        _item("For RFP No. 4 add a privacy objection", ["4"], part="objections"),
        _item("For RFP No. 4 make the answer a plain denial", ["4"], mode="replace"),
    ]
    stage.plans[PROD] = lambda doc: StageResult(
        md=doc.md.replace(_answer(4), f"{PRIVACY} {_answer(4)}", 1), applied=(Applied("email", "4"),)
    )
    client.writes = ["Denied."]
    v, c, _jd = _run(world, _seat(), items, request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert len(c.written) == 1 and _SEATS["seat"].sent == []


#: Each write's worst case (write, audit, repair, audit at their ceilings)
#: is about $6 at this ceiling against the $10 change cap.
SIX_DOLLARS = 166_667


@pytest.mark.parametrize("docs", [1, 2])
def test_the_whole_jobs_writes_are_priced_once_before_any_is_paid(world, stage, client, monkeypatch, docs) -> None:
    """One document is written, two hold before either is paid. FALSIFIER:
    price each document as it renders and the first is written and paid
    before the second holds."""
    monkeypatch.setattr(uw, "UNIT_OUTPUT_TOKENS", SIX_DOLLARS)
    rfp = ("For RFP No. 3 make the answer a plain denial", ["3"])
    rog = ("For special rog No. 1 make the answer a plain denial", ["1"])
    asked = [rfp, rog][:docs]
    items = [_item(q, n, mode="replace") for q, n in asked]
    client.writes = ["Denied."] * docs
    v, c, _jd = _run(world, _two_kinds(), items, request=". ".join(q for q, _n in asked) + ".")
    if docs == 1:
        assert v.outcome == "delivered", v.reason
        return
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: over_cap:"), v.reason
    assert c.written == [] and c.audited == [] and _SEATS["seat"].sent == []


def test_the_whole_job_price_never_adds_the_fixed_allowance_again(world, stage, client, monkeypatch) -> None:
    """FALSIFIER: price the writes with ``fixed_usd=None`` and the change
    job's allowance is counted twice, holding a change it can pay for."""
    seen: list[float | None] = []
    real = uw.price_chars

    def spy(firm, chars, limits, spent, fixed_usd):
        seen.append(fixed_usd)
        return real(firm, chars, limits, spent, fixed_usd)

    monkeypatch.setattr(uw, "price_chars", spy)
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = ["Denied."]
    v, _c, _jd = _run(world, _seat(), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "delivered", v.reason
    assert seen and set(seen) == {0.0}


def test_r21_1_an_answer_the_rule_stage_lengthened_is_priced_as_lengthened(world, stage, client, monkeypatch) -> None:
    """Review r21, 1: the price read the filed answers before the rule stage
    ran. Two documents: the interrogatories' answer is cheap, and the stage
    lengthens the production answer past the cap. Priced as staged, the job
    holds before either is written. FALSIFIER: price the filed answers and the
    interrogatories' write is paid before the production write holds."""
    monkeypatch.setattr(uw, "UNIT_OUTPUT_TOKENS", LENGTH_CEILING)
    long = "Responding party adds an invented sentence for length. " * LONG_REPEATS
    stage.plans[PROD] = lambda doc: StageResult(
        md=doc.md.replace(_answer(3), f"{_answer(3)} {long.strip()}", 1), applied=(Applied("rule:wr-plain", "3"),)
    )
    asked = [("For special rog No. 1 make the answer a plain denial", ["1"]),
             ("For RFP No. 3 make the answer a plain denial", ["3"])]  # fmt: skip
    client.writes = ["Denied.", "Denied."]
    items = [_item(q, n, mode="replace") for q, n in asked]
    v, c, _jd = _run(world, _two_kinds(), items, request=". ".join(q for q, _n in asked) + ".")
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: over_cap:"), v.reason
    assert stage.seen and c.written == [] and c.audited == [] and _SEATS["seat"].sent == []


def test_r21_1_the_same_two_answers_unlengthened_are_written(world, stage, client, monkeypatch) -> None:
    """The control: without the stage's lengthening the two writes fit the cap."""
    monkeypatch.setattr(uw, "UNIT_OUTPUT_TOKENS", LENGTH_CEILING)
    asked = [("For special rog No. 1 make the answer a plain denial", ["1"]),
             ("For RFP No. 3 make the answer a plain denial", ["3"])]  # fmt: skip
    client.writes = ["Denied.", "Denied."]
    items = [_item(q, n, mode="replace") for q, n in asked]
    v, c, _jd = _run(world, _two_kinds(), items, request=". ".join(q for q, _n in asked) + ".")
    assert v.outcome == "delivered", v.reason
    assert len(c.written) == 2


#: A ceiling at which two plain writes fit the $10 change cap, and a stage
#: lengthening one answer by about ``LONG_REPEATS`` sentences does not.
LENGTH_CEILING = 50_000
LONG_REPEATS = 40_000


def test_r21_2_a_write_that_adds_an_objection_nobody_asked_for_holds(world, stage, client) -> None:
    """Review r21, 2: only a dropped objection was caught. FALSIFIER: check
    one direction and an objection the writer made up is filed."""
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = [f"{OBJ} Denied."]
    v, _c, _jd = _run(world, _seat(), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert _SEATS["seat"].sent == []


@pytest.mark.parametrize(
    "case, blob, quote, numbers, needs, write",
    [
        # An answer that contradicts the objection it keeps.
        ("contradicts", {3: f"{OBJ} {_answer(3)}"}, "For RFP No. 3 make the answer a plain denial", ["3"], False,
         f"{OBJ} Responding party will produce every record without limit as to time."),
        # A fact, unquoted, that no record holds.
        ("unsupported", None, "For RFP No. 7 fill in the answer from the records", ["7"], True,
         f"{_answer(7)} Responding party was seen at the Exampletown Clinic on four invented dates."),
    ],
)  # fmt: skip
def test_r21_3_the_first_drafts_audit_holds_what_the_free_checks_pass(
    world, stage, client, case, blob, quote, numbers, needs, write
) -> None:
    """Review r21, 3: a written answer met only the free checks. It now gets
    the first draft's model audit over its own records, one repair, then
    ``check_failed``. FALSIFIER: skip the audit and both are filed."""
    if needs:
        _records(world, CLINIC)
    client.writes = [write, f"{write} Invented second wording."]
    client.audits = [finding("invented claim"), finding("invented claim")]
    v, c, _jd = _run(world, _seat(_twenty(blob) if blob else None), [_item(quote, numbers, mode="replace" if not needs else "add", needs_records=needs)], request=quote + ".")  # fmt: skip
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), (case, v.reason)
    assert len(c.written) == 2 and len(c.audited) == 2 and _SEATS["seat"].sent == []
    assert "invented claim" not in v.reason


def test_an_answer_the_audit_refuses_is_repaired_once_and_filed_when_the_repair_passes(world, stage, client) -> None:
    """FALSIFIER: hold on the first audit finding and a repaired answer is never filed."""
    _records(world, CLINIC)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"{_answer(7)} Responding party was seen on four invented dates.", f"{_answer(7)} {SEVEN}"]
    client.audits = [finding("four invented dates")]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    assert f"{_answer(7)} {SEVEN}" in text_of(_sent(world, "file-rfp"))
    assert len(c.written) == 2 and len(c.audited) == 2
    assert "four invented dates" in c.written[1]  # the repair was told what the audit found
    assert all("Exampletown Clinic intake.pdf" in a for a in c.audited)  # its own records, under audit


def test_the_audit_is_in_the_price(world, stage, client, monkeypatch) -> None:
    """Without the audits a write here prices under the cap; with them, over.
    FALSIFIER: leave the audit out of the worst case and the writer is paid past the cap."""
    monkeypatch.setattr(uw, "UNIT_OUTPUT_TOKENS", 360_000)
    email = "For RFP No. 3 make the answer a plain denial."
    client.writes = ["Never asked."]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: over_cap:"), v.reason
    assert c.written == []


POLICY = "coverage applies only to the vehicle named on the declarations page"


def test_a_rewrite_with_no_records_may_quote_what_the_filed_document_already_says(world, stage, client) -> None:
    """FALSIFIER: check a no-records write against its records alone (none)
    and a quotation of the filed document fails twice."""
    blob = _twenty({5: f'{_answer(5)} The policy reads "{POLICY}".'})
    email = "For RFP No. 3 make the answer a plain denial citing the policy."
    words = f'Denied. The policy reads "{POLICY}".'
    client.writes = [words, words]
    v, _c, _jd = _run(world, _seat(blob), [_item(email[:-1], ["3"], mode="replace")], request=email)
    assert v.outcome == "delivered", v.reason
    assert words in text_of(_sent(world, "file-rfp"))


def test_a_quote_only_another_responses_records_hold_is_refused(world, stage, client, monkeypatch) -> None:
    """No. 7 quotes a sentence only No. 9's records hold. FALSIFIER: check every
    response against all the packs joined and No. 7's quote passes."""
    _records(world, CLINIC)
    nine = "Discharge note: the clinic kept her overnight for observation and scans."

    def packs(data, st, unit_text, instruction, *a, **kw):
        own = nine if "item 9" in unit_text else "Intake at Exampletown Clinic for neck pain."
        return rs.Pack(text=f"[Exampletown Clinic intake.pdf p.1]\n{own}\n", cap=0, pages_read=1)

    monkeypatch.setattr(rs, "touched_pack", packs)
    email = "For RFP No. 7 and No. 9 fill in the answer from the records."
    item = _item(email[:-1], ["7", "9"], needs_records=True)
    bad7 = f"{_answer(7)} {BAD}"
    client.writes = [bad7, bad7, f"{_answer(9)} {BAD}"]
    v, c, _jd = _run(world, _seat(), [item], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: check_failed:"), v.reason
    assert "response(s) 7:" in v.reason and _SEATS["seat"].sent == []


def test_the_corpus_of_a_response_is_its_own_records_and_the_filed_document() -> None:
    class Run:
        def _udir(self, k):
            return self.d

    run = Run()
    import tempfile

    run.d = Path(tempfile.mkdtemp())
    (run.d / "base.md").write_text("FILED", encoding="utf-8")
    got = wa._corpus(run, 0, {"7": rs.Pack("SEVEN", 0, 1), "9": rs.Pack("NINE", 0, 1), "3": None})
    assert got == {"7": "SEVEN\n\nFILED", "9": "NINE\n\nFILED", "3": "FILED"}


@pytest.mark.parametrize("matter", ["0f0f0f0f-0000-4000-8000-0000000000ff", None])
def test_r21_4_records_of_another_or_an_unknown_matter_are_never_copied_and_the_matter_is_read_again(
    world, stage, client, monkeypatch, matter
) -> None:
    """Review r21, 4: a delivering job of another matter, or with no record of
    its matter, held. Its records are never copied; this job's own matter is
    read again and the answer is written. FALSIFIER: copy without the check
    and the other matter's file is in the writer's prompt; hold and nothing is written."""
    data = _records(world, [("o", "Othertown Hospital chart.pdf", "/Medical", ["An invented other chart."])],
                    matter=matter or MATTER)  # fmt: skip
    if matter is None:
        (data.parent / "job.json").unlink()
    asked: list[str] = []

    def reads(run, d):
        asked.append(str(run.job.matter_id))
        (d / "text").mkdir(parents=True, exist_ok=True)
        p = d / "text" / "m.txt"
        p.write_text("[p.1]\nIntake at Exampletown Clinic for neck pain.\n", encoding="utf-8")
        row = {"id": "m", "name": "Exampletown Clinic intake.pdf", "folder": "/Medical", "ext": ".pdf", "pages": 1,
               "transcribe": [], "text_path": str(p), "chars": 0, "source_path": str(p)}  # fmt: skip
        (d / "extracted.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")

    monkeypatch.setattr(wa, "read_file", reads)
    email = "For RFP No. 7 fill in the answer from the records."
    client.writes = [f"{_answer(7)} {SEVEN}"]
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "delivered", v.reason
    assert asked == [MATTER]
    assert "Exampletown Clinic intake.pdf" in c.written[0] and "Othertown" not in c.written[0]


def test_r21_5_carry_has_no_objection_reader_of_its_own() -> None:
    """Review r21, 5: ``carry._is_objection`` was a second reader beside ``vocab.objects``."""
    from jobs.drafting.paper import carry

    assert not hasattr(carry, "_is_objection")


def test_the_set_type_has_one_source(monkeypatch, tmp_path) -> None:
    """The records and the writer read the set type from ``base.json``, never
    the hint. FALSIFIER: give the writer the hint and it drafts under another set's rules."""
    from jobs.drafting import finish

    seen: list[str] = []
    monkeypatch.setattr(finish, "writer", lambda run, wd, a, st, b, c: seen.append(st))
    run = SimpleNamespace(_ujson=lambda k, n: {"set_type": "special_interrogatories"},
                          _hint=lambda k: "form_interrogatories", _udir=lambda k: tmp_path)  # fmt: skip
    wa._drafter(run, 0)
    assert seen == ["special_interrogatories"] == [wa.set_type(run, 0)]

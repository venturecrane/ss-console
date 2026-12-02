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
from test_drafting_revise_book import _SEATS, _run, _sent, _track, stage, world  # noqa: F401 - pytest fixtures
from test_drafting_revise_onepath import _answer, _parts_changed, _render, _seat, _twenty
from test_drafting_revise_set import NAMES, SetSeat, response_doc, text_of

from jobs.drafting import response_scope as rs, unit_writer as uw
from jobs.drafting.revise import instructions as ins

PRIOR = "01JAAAAAAAAAAAAAAAAAAAAAAA"  # the delivering job of ``test_drafting_revise_set._units``
SEVEN = "Responding party will produce the intake form from the Exampletown Clinic visit."
#: A 40+ character quotation no record holds: the first draft's own check refuses it.
BAD = 'Responding party states "the clinic kept her overnight for observation and scans" as recorded.'


class WriteClient:
    """The doorway's client: the instruction read answers ``items``, each
    writer call the next of ``writes`` (streamed, as the writer asks)."""

    def __init__(self, items: list[dict], writes: list[str]) -> None:
        self.items, self.writes = items, list(writes)
        self.calls: list[str] = []
        self.written: list[str] = []
        self.messages = SimpleNamespace(create=self._create, stream=self._stream)

    @staticmethod
    def _reply(text: str) -> Any:
        usage = SimpleNamespace(input_tokens=500, output_tokens=100, cache_read_input_tokens=0,
                                cache_creation_input_tokens=0)  # fmt: skip
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn", usage=usage)

    def _create(self, **params: Any) -> Any:
        assert params["system"] == ins.SYSTEM, "only the instruction read is not streamed"
        self.calls.append(params["messages"][-1]["content"])
        return self._reply(json.dumps({"items": self.items}))

    def _stream(self, **params: Any) -> Any:
        user = params["messages"][-1]["content"]
        user = user if isinstance(user, str) else user[0]["text"]
        self.calls.append(user)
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

    def factory(items, writes=()):
        made["c"] = WriteClient(list(items), list(writes))
        return made["c"]

    holder = SimpleNamespace(writes=[])
    monkeypatch.setattr(tb, "Client", lambda items: factory(items, holder.writes))
    return holder


def _records(world: Path, files: list[tuple[str, str, str, list[str]]], variant: str = "requests_for_production") -> Path:  # fmt: skip
    """The delivering job's data dir: its extracted text and scope, as a first draft leaves them."""
    data = world / "jobs" / PRIOR / "data"
    (data / "text").mkdir(parents=True, exist_ok=True)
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


def test_one_answerable_and_one_unreadable_response_holds_unread_and_files_and_pays_nothing(world, stage, client) -> None:
    """The production response reads the file inventory; the special
    interrogatory's set type reads nothing in scope (a photograph). Neither is
    written. FALSIFIER: check records per document as it renders and the
    production answer is written and paid for before the hold."""
    _records(world, [("x", "IMG_0001.jpg", "/Scene", ["a photograph"])], "special_interrogatories")
    email = "For RFP No. 2 fill in the answer from the records. For special rog No. 1 fill in the answer from the records."
    items = [
        _item("For RFP No. 2 fill in the answer from the records", ["2"], needs_records=True),
        _item("For special rog No. 1 fill in the answer from the records", ["1"], needs_records=True),
    ]
    client.writes = ["Never asked."]
    v, c, _jd = _run(world, _two_kinds(), items, request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert v.reason.endswith("nothing was filed") and "photograph" not in v.reason
    assert c.written == [] and stage.seen == [] and _SEATS["seat"].sent == []


def test_records_the_delivering_job_no_longer_has_hold_unread(world, stage, client) -> None:
    email = "For RFP No. 7 fill in the answer from the records."
    v, c, _jd = _run(world, _seat(), [_item(email[:-1], ["7"], needs_records=True)], request=email)
    assert v.outcome == "failed" and v.reason.startswith("held_for_smd: unread:"), v.reason
    assert c.written == [] and _SEATS["seat"].sent == []


def test_a_write_over_the_jobs_cap_holds_over_cap_and_the_writer_calls_nothing(world, stage, client, monkeypatch) -> None:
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

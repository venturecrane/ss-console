"""The exhibit stage's paid readings, holds and reply block, PR 2 (plan
2026-12-01, Examples 2 to 6; the holds of "Holds never take the responses down").

``exhibit_stage.stage`` runs on the PR 1 kit's matter with a scripted doorway:
every model answer is a value from a closed list, and code decides what it
means. Every name and number is invented (``exhibits_build_kit``).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import exhibits_build_kit as K
from jobs.drafting import exhibit_reads as R, exhibit_stage as S, exhibits as X
from jobs.stages import vision, whose_page
from workspace_broker import delivered_exhibits, delivered_matter


@pytest.fixture(autouse=True)
def _proven(monkeypatch):
    monkeypatch.setattr(S, "proven", lambda run_dir=None: True)


class Doorway:
    """Answers by prompt: a picture read's text by page, a kind batch per page
    label, a whose-page look by page. ``fail`` names what does not come back."""

    def __init__(self, texts=None, kinds=None, looks=None, fail=()):
        self.texts, self.kinds, self.looks, self.fail = texts or {}, kinds or {}, looks or {}, set(fail)
        self.calls: list[str] = []

    def call(self, stage, *, model, system, messages, max_tokens, effort="", custom_id=""):
        self.calls.append(custom_id)
        if system == vision.SYSTEM:
            if "read" in self.fail:
                raise RuntimeError("the read did not come back")
            fid, _, p = custom_id.removeprefix("exhibit-read-").rpartition("-p")
            return SimpleNamespace(text=self.texts[(fid, int(p))], stop_reason="end_turn")
        if system.startswith(R.KIND_SYSTEM):
            labels = [c["text"][5:-1] for c in messages[0]["content"] if c["type"] == "text"]
            body = {lbl: self.kinds.get(lbl, {"sender": "provider", "addressee": "client", "kind": "record"})
                    for lbl in labels}  # fmt: skip
            return SimpleNamespace(text=json.dumps(body), stop_reason="end_turn")
        assert system == whose_page.system(), system[:80]
        if "look" in self.fail:
            raise RuntimeError("the look did not come back")
        fid, _, rest = custom_id.removeprefix("exhibit-look-").rpartition("-p")
        subject = self.looks.get((fid, int(rest.split("-")[0])), "client")
        return SimpleNamespace(text=json.dumps({"subject": subject, "basis": "name"}), stop_reason="end_turn")


class Firm:
    def __init__(self, body: dict[str, Any]) -> None:
        self.data = {**body, "firm": {"display_name": K.FIRM_NAME}}

    def model(self, _stage: str) -> str:
        return "claude-sonnet-5-5"


def _run(m: K.Matter, tmp_path: Path, doorway: Doorway, facts: dict[str, Any] | None = None) -> Any:
    job_dir = tmp_path / "job"
    job_dir.mkdir(exist_ok=True)
    facts = facts if facts is not None else K.FACTS
    logs: list[str] = []
    return SimpleNamespace(
        data=m.data, doorway=doorway, firm=Firm(K.firm()), log=logs.append, logs=logs,
        job=SimpleNamespace(matter_id="m-1", job_dir=job_dir), _json=lambda _name: facts,
    )  # fmt: skip


def _stage(tmp_path: Path, doorway: Doorway, files: list[K.File] | None = None, facts=None):
    m = K.make(tmp_path, files if files is not None else K.main_files())
    run = _run(m, tmp_path, doorway, facts)
    return m, run, S.stage(run, K.PLAN)


def _reply(m: K.Matter, filed: list[str]) -> str:
    rec = S.built_record(m.data)
    X._atomic(m.data / X.BUILT, {**rec, "filed": filed})
    return delivered_exhibits.render({"exhibits": S.reply(m.data)}, delivered_matter._s)


# ---- Examples 2 to 6: what is kept, what the reply says ---------------------------------------


@pytest.fixture
def main(tmp_path):
    """The kit's matter; the look calls the unidentified statement nobody's."""
    door = Doorway(looks={("4", 2): "none"})
    m, run, rec = _stage(tmp_path, door)
    assert rec is not None and rec["hold"] is None, run.logs
    return m, run, rec, door


def test_example_2_another_persons_whole_chart_is_in_no_exhibit_and_the_reply_names_it_by_place(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    assert "2" not in {d["id"] for d in a["documents"]}
    other = [o for o in rec["delivery"]["other"] if o["whole"]]
    assert other == [{"letter": "A", "position": 2, "pages": 5, "whole": True}]
    text = _reply(m, ["A", "B", "D"])
    assert "A 5-page record set, the second document listed for Exhibit A, belongs to a different person" in text
    assert "Inpatient chart" not in text


def test_example_3_the_exhibit_starts_after_the_leading_paperwork_and_the_reply_counts_it(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    assert a["documents"][0]["pages"][0] == 4
    left = rec["delivery"]["left_out"]
    assert left["cover"] == 1 and left["request_letter"] >= 1 and left["authorization"] >= 1
    text = _reply(m, ["A", "B", "D"])
    assert "fax and vendor cover sheets (1 page)" in text


def test_example_4_two_pages_of_another_person_inside_the_clients_chart_are_left_out_and_named(main):
    m, _run_, rec, _ = main
    a = next(b for b in rec["built"] if b["letter"] == "A")
    chart = next(d for d in a["documents"] if d["id"] == "1")
    assert 10 not in chart["pages"] and 11 not in chart["pages"]
    assert {"letter": "A", "position": 1, "pages": 2, "whole": False} in rec["delivery"]["other"]
    assert "Of the first document listed for Exhibit A, 2 pages showing a different person were left out." in _reply(
        m, ["A", "B", "D"]
    )


def test_example_5_a_statement_the_look_cannot_tie_to_anyone_is_kept_and_named_for_review(main):
    m, _run_, rec, door = main
    assert any(c.startswith("exhibit-look-4-p2") for c in door.calls)
    b = next(b for b in rec["built"] if b["letter"] == "B")
    assert 2 in b["documents"][0]["pages"]
    assert rec["delivery"]["review"] >= 1
    assert "Kept in the exhibits for your review, and named in the attorney notes:" in _reply(m, ["A", "B", "D"])


def test_example_6_an_exhibit_left_with_nothing_is_not_made_and_the_reply_says_so(main):
    m, _run_, rec, _ = main
    assert "E" not in {b["letter"] for b in rec["built"]} and rec["delivery"]["none"] == ["E"]
    assert "No Exhibit E was made." in _reply(m, ["A", "B", "D"])


def test_the_reply_names_only_exhibits_filed(main):
    """A built exhibit no response produced from is not filed and not named."""
    m, *_ = main
    text = _reply(m, ["A"])
    assert "Exhibit A (" in text and "Exhibit B (" not in text and "Exhibit D (" not in text


def test_a_held_job_has_no_exhibit_block_and_the_reply_says_nothing_of_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and S.reply(m.data) is None
    assert delivered_exhibits.render({}, delivered_matter._s) == ""


# ---- the paid readings -----------------------------------------------------------------------


def _scanned(tmp_path: Path, kind: dict[str, str], fail=()):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.record(2), K.SCANNED, K.record(3)])]  # fmt: skip
    door = Doorway(texts={("1", 3): K.record(5)}, kinds={"1.3": kind}, fail=fail)
    return (*_stage(tmp_path, door, files), door)


def test_a_scanned_page_is_read_once_and_code_reads_its_text_like_any_page(tmp_path):
    m, run, rec, door = _scanned(tmp_path, {"sender": "provider", "addressee": "client", "kind": "record"})
    assert rec is not None and rec["hold"] is None, run.logs
    assert rec["built"][0]["documents"][0]["pages"] == [1, 2, 3, 4]
    assert door.calls.count("exhibit-read-1-p3") == 1
    # A resumed job pays for nothing again.
    again = Doorway(texts={}, kinds={})
    R.Readers(m.data, again, X.sources(m.data), read_model="claude-sonnet-5-5", kind_model="", look_model="",
              firm="").read([("1", 3)])  # fmt: skip
    assert again.calls == []


def test_a_scanned_page_the_firm_sent_is_left_out_by_code(tmp_path):
    m, run, rec, _ = _scanned(tmp_path, {"sender": "firm", "addressee": "provider", "kind": "record"})
    assert rec is not None and rec["built"][0]["documents"][0]["pages"] == [1, 2, 4]
    assert rec["delivery"]["left_out"] == {"firm_paper": 1}


def test_a_read_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec, _ = _scanned(tmp_path, {}, fail={"read"})
    assert rec is None
    assert S.held(m.data) == "exhibit_hold: read_failed: 1 page read(s) did not come back"
    assert not (m.data / K.xp.FILE).exists() and (m.data / S.HELD_PLAN).is_file()


def test_a_look_that_does_not_come_back_holds_the_exhibits(tmp_path):
    m, run, rec = _stage(tmp_path, Doorway(fail={"look"}))
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: look_failed:")


def test_a_kind_answer_off_the_list_is_asked_twice_then_holds(tmp_path):
    m, run, rec, door = _scanned(tmp_path, {"sender": "firm", "addressee": "provider", "kind": "memo"})
    assert rec is None and str(S.held(m.data)).startswith("exhibit_hold: batch_short:")
    assert sum(c.startswith("exhibit-kind-") for c in door.calls) == 2


def test_a_joint_matter_holds_before_any_reading(tmp_path):
    door = Doorway()
    facts = {**K.FACTS, "client_names": [K.CLIENT, "Second Client"]}
    m, run, rec = _stage(tmp_path, door, facts=facts)
    assert rec is None and S.held(m.data) == "exhibit_hold: a matter with more than one client" and door.calls == []


def test_an_exhibit_losing_most_of_its_record_pages_to_another_person_holds(tmp_path):
    files = [K.File("1", "Clinic chart.pdf", "/Medical/Clinic", "medical_records",
                    [K.record(1), K.other_page(1), K.other_page(2), K.other_page(3)])]  # fmt: skip
    m, run, rec = _stage(tmp_path, Doorway(), files)
    assert rec is None and "Exhibit A would lose 3 of the 4 pages" in str(S.held(m.data))


# ---- the price ------------------------------------------------------------------------------


def test_the_price_counts_every_reading_the_stage_may_pay_for():
    rows = [
        {"needs_read": True, "whose": "unconfirmed", "kind": "record"},
        {"needs_read": True, "whose": "unconfirmed", "kind": "record", "unbuildable": True},
        {"whose": "unconfirmed", "kind": "record"},
        {"whose": "unconfirmed", "kind": "cover"},
        {"whose": "client", "kind": "record"},
    ]
    assert S.counts(rows, stored=0) == {"reads": 1, "kinds": 1, "looks": 2}
    assert S.counts(rows, stored=1) == {"reads": 0, "kinds": 1, "looks": 2}


def test_a_model_with_no_rate_is_never_priced_at_zero():
    from jobs.budget import BudgetError

    class Pricing:
        def rate_for(self, model):
            raise BudgetError(f"no rate for {model}")

    with pytest.raises(BudgetError):
        R.price(Pricing(), 0.012, "a", "b", reads=1, kinds=1, looks=1)

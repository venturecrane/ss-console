"""`visit_check` as a stage, at $0 (plan chron-visit-first, steps 4, 5 and 7).

The pure checks are held by ``test_visit_first_answer_key.py``; this file
runs the stage on a small invented run directory with a fake client: the
repair accepted and rejected, the coverage lever, the endings 0 / 2 / 3 / 75,
a resume that reuses the saved answer (a client that raises on any call),
and the measure command printing no word of the record. Every value is invented.
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest

from jobs.medchron import config as config_mod
from jobs.stages import saved_answers as SA, visit_check as V
from jobs_testkit import FIRM_CONFIG

UNIT = "u1"
PACKET = (
    "[visit v001 | date of service 03/04/2025 | Northgate Medical Center | every print of this one visit follows]\n\n"
    "=== FILE: ed-a.pdf (fileId f1) ===\n[p.1]\nVital signs: BP 124/88, HR 92.\nNo loss of consciousness.\n"
    "[p.2]\nCyclobenzaprine 10 mg given by mouth.\n"
)
ENTRY = (
    "03/04/2025\nNorthgate Medical Center | History\n\n"
    "Blood pressure was BP 142/88 and HR 92. (Exhibit 1 - p. 1)\n\n"
    "Cyclobenzaprine 10 mg was given by mouth. (Exhibit 1 - p. 2)\n"
)
RESIDUAL_PACKET = (
    "=== FILE: pt.pdf (fileId f2) ===\n[p.1]\nPhysical therapy note. Pain 6 of 10. No numbness.\n"
    "[p.2]\nPain 8 of 10 at the end of the session.\n"
)
#: An entry from a residual window: no visit holds it.
RESIDUAL_ENTRY = "04/01/2025\nRehab Clinic | History\n\nPain was 7 of 10. (Exhibit 2 - p. 1)\n"
RES_GOOD = {"replace": [{"id": "P1", "t": "Pain was 6 of 10.", "pages": ["E2-p1"]}], "add": []}
RES_BAD = {"replace": [{"id": "P1", "t": "Pain was 9 of 10.", "pages": ["E2-p1"]}], "add": []}
GOOD = {"replace": [{"id": "P1", "t": "Blood pressure was BP 124/88 and HR 92. There was no loss of consciousness.",
                     "pages": ["E1-p1"]}], "add": []}  # fmt: skip
BAD = {"replace": [{"id": "P1", "t": "Blood pressure was BP 152/88 and HR 92. No loss of consciousness.",
                    "pages": ["E1-p1"]}], "add": []}  # fmt: skip


class Client:
    """The doorway's shape: ``call(stage, **request)`` -> ``.text``, ``.stop_reason``."""

    def __init__(self, replies: list[Any] | None = None, stop: str = "end_turn") -> None:
        self.replies, self.stop, self.calls = list(replies or []), stop, []

    def call(self, stage: str, **kw: Any) -> NS:
        if self.replies is None:
            raise AssertionError("no model call expected")
        self.calls.append((stage, kw))
        reply = self.replies.pop(0) if self.replies else {}
        return NS(text=json.dumps(reply), stop_reason=self.stop)


class Raises(Client):
    def call(self, stage: str, **kw: Any) -> NS:
        raise AssertionError("a resume must not call the model")


def build(tmp_path: Path, merged: str = ENTRY, singles: str = "", form: str = "visit_first") -> Path:
    d = tmp_path / "slug" / "runs" / UNIT
    (d / "visit-packets").mkdir(parents=True)
    (d / "visit-packets" / "001.txt").write_text(PACKET, encoding="utf-8")
    (d / "visit-packets" / "002.txt").write_text(RESIDUAL_PACKET, encoding="utf-8")
    rec = {"form": "visit_first",
           "packets": [{"i": 1, "kind": "visit", "vid": "v001", "file": "visit-packets/001.txt"},
                       {"i": 2, "kind": "residual", "vid": "", "file": "visit-packets/002.txt"}],
           "visits": [{"vid": "v001", "date": "2025-03-04", "facility": "Northgate Medical Center"}]}  # fmt: skip
    (d / "visits.json").write_text(json.dumps(rec), encoding="utf-8")
    (d / "exhibit_map.json").write_text(json.dumps({"ed-a.pdf": 1, "pt.pdf": 2}), encoding="utf-8")
    (d / "form.json").write_text(json.dumps({"visits": form}), encoding="utf-8")
    (d / "merged.md").write_text(merged, encoding="utf-8")
    (d / "entries.md").write_text(singles, encoding="utf-8")
    return d


def sr(d: Path, client: Client, levers: dict[str, Any] | None = None) -> NS:
    data = dict(FIRM_CONFIG)
    data["levers"] = {**(data.get("levers") or {}), **(levers or {})}
    cfg = config_mod.FirmConfig(path=Path("<test>"), data=data)
    return NS(slug_dir=d.parent.parent, unit=NS(unit=UNIT), cfg=cfg, log=lambda _m: None, doorway=client)


def test_an_accepted_repair_is_delivered_with_a_counts_row(tmp_path: Path) -> None:
    d = build(tmp_path)
    c = Client([GOOD])
    assert V.run(sr(d, c)) == 0
    assert len(c.calls) == 1 and c.calls[0][0] == V.STAGE
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert "124/88" in out and "142/88" not in out and "(Exhibit 1 - p. 1)" in out
    check = json.loads((d / "visits.json").read_text(encoding="utf-8"))["check"]
    assert check["accepted"] == 1 and check["fabrication_left"] == 0 and check["misses_left"] == 0
    assert list((d / V.ANSWERS).glob("repair-*.json"))


def test_a_rejected_repair_changes_nothing_and_holds(tmp_path: Path) -> None:
    d = build(tmp_path)
    assert V.run(sr(d, Client([BAD, BAD]))) == V.EXIT_HELD
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY
    rec = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert (
        rec["rejected"] == 1
        and rec["fabrication_left"] >= 1
        and "check" not in json.loads((d / "visits.json").read_text(encoding="utf-8"))
    )


def test_a_reply_naming_an_unknown_page_is_asked_again(tmp_path: Path) -> None:
    d = build(tmp_path)
    wrong = {"replace": [{"id": "P1", "t": "BP 124/88.", "pages": ["E9-p9"]}], "add": []}
    c = Client([wrong, GOOD])
    assert V.run(sr(d, c)) == 0 and len(c.calls) == 2


def test_a_resume_reuses_the_saved_answer_and_calls_nothing(tmp_path: Path) -> None:
    d = build(tmp_path)
    assert V.run(sr(d, Client([GOOD]))) == 0
    first = (d / "merged.md").read_text(encoding="utf-8")
    assert V.run(sr(d, Raises())) == 0
    assert (d / "merged.md").read_text(encoding="utf-8") == first


def test_an_added_paragraph_closes_a_coverage_miss(tmp_path: Path) -> None:
    fixed = ENTRY.replace("BP 142/88", "BP 124/88")
    d = build(tmp_path, merged=fixed)
    add = {"replace": [], "add": [{"after": "P1", "t": "There was no loss of consciousness.", "pages": ["E1-p1"]}]}
    assert V.run(sr(d, Client([add]))) == 0
    out = (d / "merged.md").read_text(encoding="utf-8")
    assert out.index("no loss of consciousness") < out.index("Cyclobenzaprine")


def test_misses_within_the_lever_deliver(tmp_path: Path) -> None:
    d = build(tmp_path, merged=ENTRY.replace("BP 142/88", "BP 124/88"))
    assert V.run(sr(d, Client([{"replace": [], "add": []}]))) == V.EXIT_HELD
    d2 = build(tmp_path / "b", merged=ENTRY.replace("BP 142/88", "BP 124/88"))
    assert V.run(sr(d2, Client([{"replace": [], "add": []}]), {V.LEVER: 1})) == 0


def test_a_faithful_entry_asks_nothing(tmp_path: Path) -> None:
    whole = ENTRY.replace("BP 142/88 and HR 92.", "BP 124/88 and HR 92. No loss of consciousness.")
    d = build(tmp_path, merged=whole)
    assert V.run(sr(d, Raises())) == 0


def test_two_entries_for_one_visit_hold_before_any_call(tmp_path: Path) -> None:
    d = build(tmp_path, singles=ENTRY)
    assert V.run(sr(d, Raises())) == V.EXIT_REPEAT
    assert json.loads((d / V.RECORD).read_text(encoding="utf-8"))["repeated_visits"] == 1


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_a_refused_or_cut_off_repair_fails_resumable_and_keeps_its_answers(tmp_path: Path, stop: str) -> None:
    d = build(tmp_path)
    c = Client([GOOD, GOOD], stop=stop)
    assert V.run(sr(d, c)) == V.EXIT_INFRA
    assert len(c.calls) == SA.ATTEMPTS and list((d / V.ANSWERS).glob("repair-*.json"))
    if stop == "max_tokens":
        assert c.calls[-1][1]["max_tokens"] == SA.RETRY_MAX_TOKENS
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY
    assert V.run(sr(d, Client([GOOD]))) == 0  # the resume asks again and delivers


def test_another_form_is_not_checked(tmp_path: Path) -> None:
    d = build(tmp_path, form="each_writeup")
    assert V.run(sr(d, Raises())) == 0
    assert (d / "merged.md").read_text(encoding="utf-8") == ENTRY


def test_measure_prints_counts_and_no_word_of_the_record(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    d = build(tmp_path)
    assert V.main(["measure", str(d)]) == 0
    out = capsys.readouterr().out
    assert "v001" in out and "number" in out and "negated" in out
    for word in ("142", "124", "Northgate", "consciousness", "Cyclobenzaprine", "ed-a"):
        assert word.lower() not in out.lower(), word
    assert not (d / V.ORIG).exists()  # measure writes nothing


def test_saved_answers_reuse_a_valid_answer_and_raise_typed_errors(tmp_path: Path) -> None:
    ok = Client([{"a": 1}])
    got = SA.ask(ok, "sys", "m", "u", tmp_path, stage="s", kind="k")
    assert got == {"a": 1} and SA.ask(Raises(), "sys", "m", "u", tmp_path, stage="s", kind="k") == {"a": 1}
    with pytest.raises(SA.Refused):
        SA.ask(Client([{}, {}], stop="refusal"), "sys", "m", "other", tmp_path, stage="s", kind="k")
    with pytest.raises(SA.Invalid):
        SA.ask(Client([{}, {}]), "sys", "m", "third", tmp_path, stage="s", kind="k", validate=lambda _d, _a: None)


FAITHFUL = ENTRY.replace("BP 142/88 and HR 92.", "BP 124/88 and HR 92. No loss of consciousness.")


def test_a_residual_entry_gets_the_fabrication_check_and_the_repair(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    c = Client([RES_GOOD])
    assert V.run(sr(d, c)) == 0 and len(c.calls) == 1
    assert "Pain was 6 of 10. (Exhibit 2 - p. 1)" in (d / "entries.md").read_text(encoding="utf-8")
    row = json.loads((d / V.RECORD).read_text(encoding="utf-8"))
    assert row["residual_checked"] == 1 and row["residual_held"] == 0 and row["checked"] == 1


def test_a_residual_entry_still_wrong_after_the_repair_holds(tmp_path: Path) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    assert V.run(sr(d, Client([RES_BAD, RES_BAD]))) == V.EXIT_HELD
    assert (d / "entries.md").read_text(encoding="utf-8") == RESIDUAL_ENTRY
    assert json.loads((d / V.RECORD).read_text(encoding="utf-8"))["residual_held"] == 1


def test_a_residual_entry_widens_on_a_labelled_value_and_skips_coverage(tmp_path: Path) -> None:
    """Pain 8 is printed on p. 2 only: the citation widens at $0. The page's
    "No numbness" is not an item: a residual entry has no visit to cover."""
    entry = RESIDUAL_ENTRY.replace("Pain was 7 of 10.", "Pain was 8 of 10.")
    d = build(tmp_path, merged=FAITHFUL, singles=entry)
    assert V.run(sr(d, Raises())) == 0
    assert "(Exhibit 2 - p. 1, 2)" in (d / "entries.md").read_text(encoding="utf-8")


def test_a_residual_entry_with_a_bare_number_off_its_page_goes_to_the_repair(tmp_path: Path) -> None:
    """A bare number found only on another page never widens the citation."""
    entry = RESIDUAL_ENTRY.replace("Pain was 7 of 10.", "The session lasted 8 minutes.")
    d = build(tmp_path, merged=FAITHFUL, singles=entry)
    assert V.run(sr(d, Client([{"replace": [], "add": []}]))) == V.EXIT_HELD


def test_measure_reports_residual_entries_on_their_own_line(tmp_path: Path, capsys: pytest.CaptureFixture) -> None:
    d = build(tmp_path, merged=FAITHFUL, singles=RESIDUAL_ENTRY)
    assert V.main(["measure", str(d)]) == 0
    lines = capsys.readouterr().out.splitlines()
    res = [ln for ln in lines if ln.startswith("residual:")]
    assert res == ["residual: 1 entries, 1 with a fabrication problem, widened 0, fabrication {'number': 1}"]
    assert not any(w in " ".join(lines).lower() for w in ("pain", "rehab", "pt.pdf", " 7 "))
